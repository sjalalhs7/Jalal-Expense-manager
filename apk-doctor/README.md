# Jalal APK Doctor

A small, privacy-conscious APK inspection tool for Android app install troubleshooting.

## What it checks
- APK ZIP integrity and Android manifest presence
- Package name, version, minimum/target SDK
- Native library ABIs and DEX files
- Split APK marker
- Signature metadata and certificate SHA-256 when exposed by the parser
- Differences between two APK files
- Common Android Package Manager installation failure codes pasted by the user

## Important limitation
A browser cannot read Android's private Package Manager logs or install an APK on the device. A generic "App wasn't installed" toast does not contain the root cause. For a definitive device-specific diagnosis, provide the exact INSTALL_FAILED_* output or a relevant device log. This analyzer does not claim to emulate Android installation.

## Privacy and safety
Uploads are held only in a request-scoped temporary directory and removed automatically after analysis. Files are not stored in a database or made public. Maximum upload size is 80 MB. APK parsing is performed as untrusted input with ZIP entry and expansion limits.

## Run locally
```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Deploy
Use the included Render Blueprint. The service uses the free plan and has no database or persistent file storage.
