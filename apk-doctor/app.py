import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from androguard.core.apk import APK

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024
ALLOWED_EXTENSIONS = {".apk"}
MAX_ENTRIES = 30000
MAX_UNCOMPRESSED = 600 * 1024 * 1024

INSTALL_HINTS = [
    (r"INSTALL_FAILED_UPDATE_INCOMPATIBLE|signatures do not match", "SIGNATURE_MISMATCH", "A previously installed app has the same package name but a different signing key. Uninstalling the old app may remove its local data; back it up first."),
    (r"INSTALL_FAILED_NO_MATCHING_ABIS|NO_MATCHING_ABIS", "ABI_MISMATCH", "The APK contains native libraries that do not match this phone's CPU architecture."),
    (r"INSTALL_FAILED_OLDER_SDK|requires newer sdk|minimum sdk", "ANDROID_VERSION_TOO_OLD", "The APK requires a newer Android version than the phone provides."),
    (r"INSTALL_FAILED_VERSION_DOWNGRADE|version downgrade", "VERSION_DOWNGRADE", "The APK version code is lower than the version already installed."),
    (r"INSTALL_FAILED_MISSING_SPLIT|Missing split", "MISSING_SPLIT_APK", "This appears to be one part of a split APK set. Install the complete set together, not one split alone."),
    (r"INSTALL_FAILED_INVALID_APK|INSTALL_PARSE_FAILED|Failed to parse", "INVALID_OR_DAMAGED_APK", "Android could not parse this APK. The file may be incomplete, malformed, or incompatible."),
    (r"INSTALL_FAILED_INSUFFICIENT_STORAGE|not enough space", "INSUFFICIENT_STORAGE", "Android reports insufficient install space. The free storage shown in Settings may differ from the space available to the installer."),
    (r"INSTALL_FAILED_USER_RESTRICTED|blocked by policy|user restricted", "INSTALL_BLOCKED_BY_POLICY", "Android or a device policy is blocking this installation."),
    (r"INSTALL_FAILED_TEST_ONLY|test-only", "TEST_ONLY_BUILD", "This APK is marked as test-only and needs a test installation path."),
    (r"INSTALL_FAILED_DUPLICATE_PERMISSION|duplicate permission", "DUPLICATE_PERMISSION", "The package declares a permission that conflicts with another installed package."),
    (r"INSTALL_FAILED_CONFLICTING_PROVIDER|conflicting provider", "PROVIDER_CONFLICT", "A content provider authority conflicts with another installed app."),
    (r"INSTALL_FAILED_SHARED_USER_INCOMPATIBLE", "SHARED_USER_CONFLICT", "The APK's shared-user identity conflicts with an installed package."),
]

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def safe_sdk(value):
    if value in (None, "", "None"):
        return None
    try:
        return int(str(value).split(".", 1)[0])
    except (ValueError, TypeError):
        return str(value)

def analyze_apk(path, original_name):
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            if bad:
                return {"file": original_name, "status": "error", "error": "APK ZIP integrity check failed."}
            infos = zf.infolist()
            if len(infos) > MAX_ENTRIES or sum(x.file_size for x in infos) > MAX_UNCOMPRESSED:
                return {"file": original_name, "status": "error", "error": "APK expands beyond safe inspection limits."}
            names = [x.filename for x in infos]
            abis = sorted({n.split("/")[1] for n in names if n.startswith("lib/") and len(n.split("/")) > 2})
            dex = sorted(n for n in names if re.fullmatch(r"classes(\d*)\.dex", n))
            sig_entries = sorted(n for n in names if n.upper().startswith("META-INF/") and n.upper().endswith((".RSA", ".DSA", ".EC", ".SF")))
            has_manifest = "AndroidManifest.xml" in names
            if not has_manifest:
                return {"file": original_name, "status": "error", "error": "AndroidManifest.xml is missing; this is not a complete installable APK."}
        parsed = APK(path)
        package = parsed.get_package()
        if not package:
            return {"file": original_name, "status": "error", "error": "Could not read the Android package name from the manifest."}
        min_sdk = safe_sdk(parsed.get_min_sdk_version())
        target_sdk = safe_sdk(parsed.get_target_sdk_version())
        version_code = parsed.get_androidversion_code()
        version_name = parsed.get_androidversion_name()
        permissions = sorted(set(parsed.get_permissions() or []))
        cert_fingerprints = []
        cert_note = "Signature certificate fingerprint could not be extracted by this analyzer."
        try:
            certs = parsed.get_certificates()
            for cert in certs or []:
                raw = None
                if hasattr(cert, "public_bytes"):
                    try:
                        from cryptography.hazmat.primitives.serialization import Encoding
                        raw = cert.public_bytes(Encoding.DER)
                    except Exception:
                        pass
                if raw is None and hasattr(cert, "dump"):
                    raw = cert.dump()
                if raw:
                    cert_fingerprints.append(hashlib.sha256(raw).hexdigest().upper())
            if cert_fingerprints:
                cert_fingerprints = sorted(set(cert_fingerprints))
                cert_note = "Certificate fingerprint extracted from APK signature metadata; final Android install verification still requires the device/package manager."
        except Exception:
            pass
        split = None
        try:
            split = parsed.get_attribute_value("manifest", "split")
        except Exception:
            pass
        findings = []
        if min_sdk is not None and isinstance(min_sdk, int) and min_sdk > 33:
            findings.append({"level": "blocker", "title": "Minimum Android version is above Android 13", "detail": f"This APK requires API {min_sdk}; Android 13 is API 33."})
        elif min_sdk is not None and isinstance(min_sdk, int) and min_sdk > 23:
            findings.append({"level": "info", "title": "Minimum Android version", "detail": f"This APK requires Android API {min_sdk} or newer."})
        else:
            findings.append({"level": "ok", "title": "Minimum Android version", "detail": f"Minimum SDK: {min_sdk if min_sdk is not None else 'not reported'}. Android 13 (API 33) meets this minimum if it is accurate."})
        findings.append({"level": "info", "title": "Target Android version", "detail": f"Target SDK: {target_sdk if target_sdk is not None else 'not reported'}. A higher target SDK alone does not prove why an install failed."})
        findings.append({"level": "info", "title": "CPU architecture", "detail": "Native ABIs: " + (", ".join(abis) if abis else "No native libraries found; this can be normal for a pure Java/Kotlin app.")})
        if split:
            findings.append({"level": "blocker", "title": "Split APK detected", "detail": f"Split name: {split}. A split generally cannot be installed alone; the full split set is required."})
        if sig_entries:
            findings.append({"level": "ok", "title": "Signature-related files present", "detail": f"Found {len(sig_entries)} signature metadata file(s). This is not the same as confirming Android accepts the signing lineage."})
        else:
            findings.append({"level": "warning", "title": "No v1 signature metadata files", "detail": "This does not prove the APK is unsigned: newer APK signature schemes may not use META-INF certificate files. Device-side signature verification is needed."})
        return {
            "file": original_name, "status": "ok", "size_bytes": os.path.getsize(path),
            "sha256": sha256_file(path), "package": package,
            "version_code": str(version_code) if version_code is not None else None,
            "version_name": str(version_name) if version_name is not None else None,
            "min_sdk": min_sdk, "target_sdk": target_sdk, "split": split,
            "abis": abis, "dex_files": dex, "permissions": permissions,
            "signature_files": sig_entries, "certificate_sha256": cert_fingerprints,
            "certificate_note": cert_note, "findings": findings
        }
    except zipfile.BadZipFile:
        return {"file": original_name, "status": "error", "error": "The uploaded file is not a valid APK/ZIP archive."}
    except Exception as exc:
        return {"file": original_name, "status": "error", "error": f"APK parsing failed: {type(exc).__name__}: {str(exc)[:240]}"}

def interpret_install_error(text):
    if not text.strip():
        return {"status": "unknown", "code": "NO_INSTALL_LOG", "title": "The screenshot contains no diagnostic code", "detail": "A generic 'App wasn't installed' toast does not expose the Android Package Manager reason. Paste the exact INSTALL_FAILED_* message or a relevant installation log to identify the cause.", "matched": False}
    for pattern, code, detail in INSTALL_HINTS:
        if re.search(pattern, text, re.IGNORECASE):
            return {"status": "matched", "code": code, "title": code.replace("_", " ").title(), "detail": detail, "matched": True}
    if re.search(r"INSTALL_FAILED_[A-Z_]+|INSTALL_PARSE_FAILED_[A-Z_]+", text):
        match = re.search(r"(INSTALL_FAILED_[A-Z_]+|INSTALL_PARSE_FAILED_[A-Z_]+)", text)
        return {"status": "unclassified", "code": match.group(1), "title": "Android returned an installation failure code", "detail": "The exact code was captured but is not in this tool's built-in explanation list. Preserve the full message for diagnosis.", "matched": True}
    return {"status": "unknown", "code": "NO_KNOWN_INSTALL_CODE", "title": "No recognized Package Manager error code", "detail": "This text does not contain a recognized Android installation failure code. The generic installer toast alone is insufficient for a definitive diagnosis.", "matched": False}

def compare_reports(a, b):
    if a.get("status") != "ok" or b.get("status") != "ok":
        return []
    checks = [
        ("Package name", a.get("package"), b.get("package")),
        ("Version code", a.get("version_code"), b.get("version_code")),
        ("Minimum SDK", a.get("min_sdk"), b.get("min_sdk")),
        ("Target SDK", a.get("target_sdk"), b.get("target_sdk")),
        ("Native ABIs", a.get("abis"), b.get("abis")),
        ("Signing certificate SHA-256", a.get("certificate_sha256"), b.get("certificate_sha256")),
        ("Split APK marker", a.get("split"), b.get("split")),
    ]
    return [{"field": name, "first": x, "second": y, "same": x == y} for name, x, y in checks]

@app.errorhandler(413)
def too_large(_):
    return jsonify({"error": "File too large. Maximum upload size is 80 MB."}), 413

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/api/health")
def health():
    return jsonify({"status": "ok", "service": "Jalal APK Doctor", "upload_limit_mb": 80})

@app.post("/api/analyze")
def analyze():
    uploads = request.files.getlist("apks")
    uploads = [f for f in uploads if f and f.filename]
    if not uploads:
        return jsonify({"error": "Choose at least one .apk file."}), 400
    if len(uploads) > 2:
        return jsonify({"error": "Upload one APK, or two APKs to compare."}), 400
    reports = []
    with tempfile.TemporaryDirectory(prefix="apkdoctor-") as temp_dir:
        for index, upload in enumerate(uploads):
            original = Path(upload.filename).name
            if Path(original).suffix.lower() not in ALLOWED_EXTENSIONS:
                return jsonify({"error": f"{original}: only .apk files are accepted."}), 400
            path = os.path.join(temp_dir, f"upload-{index}.apk")
            upload.save(path)
            reports.append(analyze_apk(path, original))
    install_error = interpret_install_error(request.form.get("install_error", ""))
    comparison = compare_reports(reports[0], reports[1]) if len(reports) == 2 else []
    return jsonify({"reports": reports, "install_error": install_error, "comparison": comparison, "privacy": "Files are inspected in temporary storage and deleted automatically when this request finishes."})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
