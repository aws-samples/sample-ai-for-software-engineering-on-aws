#!/bin/bash
# Runs both rule packs on the build output: Google Play on the AAB, mainland China stores on the APK.
# The Google Play result decides whether the pipeline continues; the other result is only reported.
# usage: run-checks.sh <aab> <apk>
set -uo pipefail
if [ $# -ne 2 ]; then echo "usage: $0 <aab> <apk>" >&2; exit 2; fi
checks=release/checks
export AAPT2=$ANDROID_HOME/build-tools/36.0.0/aapt2 APKSIGNER=$ANDROID_HOME/build-tools/36.0.0/apksigner BUNDLETOOL_JAR=/tmp/bundletool.jar

echo "===== Google Play rule pack (AAB) ====="
node $checks/check.mjs --rules $checks/rules/google-play.json --artifact "$1" --project . --url "$CHECK_URL" --out out/report-google-play.json
google=$?
echo "===== Mainland China stores rule pack (APK) ====="
node $checks/check.mjs --rules $checks/rules/cn-stores.json --artifact "$2" --project . --url "$CHECK_URL" --out out/report-cn-stores.json

# A failed build keeps no pipeline artifacts, so the reports are stored separately.
aws s3 cp out/ "s3://$RELEASE_BUCKET/reports/$CODEBUILD_BUILD_NUMBER/" --recursive --exclude "*" --include "report-*.json" --only-show-errors
exit $google
