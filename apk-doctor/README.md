# Jalal APK Doctor

A browser-based Android APK inspection and comparison tool.

## Live app

https://jalal-apk-doctor.sjalalhs7.workers.dev/

## What it checks
- APK ZIP integrity and Android binary manifest
- Package name and version
- Minimum and target Android SDK
- Native library ABIs and DEX files
- Split APK markers
- Presence of v1 signature metadata and APK Signature Scheme v2/v3 signing blocks
- Differences between two APK builds
- Common Android Package Manager installation failure codes pasted by the user

## Privacy
The production page runs the inspection in the user's browser. APK contents are not uploaded to a server or stored by this website. The page loads the fflate ZIP library from jsDelivr; the selected APK itself stays local.

## Important limitation
A browser cannot read Android's private Package Manager logs or perform a real installation test. A generic "App wasn't installed" toast does not reveal the root cause. For a device-specific diagnosis, the exact INSTALL_FAILED_* error or relevant device log is required.

This tool is a diagnostic aid, not an emulator or a guarantee that an APK will install.

## Source
The deployed Worker serves the static page in index.html. The Worker is hosted on Cloudflare Workers using the account's workers.dev subdomain.
