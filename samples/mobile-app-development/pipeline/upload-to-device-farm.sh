#!/bin/bash
# Uploads the APK to an AWS Device Farm project, so a person can try the build on a real phone before approving it.
# usage: upload-to-device-farm.sh <apk> <project ARN>
set -euo pipefail
if [ $# -ne 2 ]; then echo "usage: $0 <apk> <project ARN>" >&2; exit 2; fi
export AWS_REGION=us-west-2 AWS_PAGER="" # Device Farm runs in US West (Oregon) only
read -r arn url < <(aws devicefarm create-upload --project-arn "$2" --type ANDROID_APP \
  --name "app-$CODEBUILD_BUILD_NUMBER.apk" --query '[upload.arn, upload.url]' --output text)
curl -fsS --retry 5 --retry-delay 2 -o /dev/null -T "$1" "$url"
for _ in $(seq 60); do
  status=$(aws devicefarm get-upload --arn "$arn" --query upload.status --output text)
  case $status in SUCCEEDED | FAILED) break ;; esac
  sleep 3
done
echo "Device Farm upload of app-$CODEBUILD_BUILD_NUMBER.apk: $status"
[ "$status" = SUCCEEDED ]
