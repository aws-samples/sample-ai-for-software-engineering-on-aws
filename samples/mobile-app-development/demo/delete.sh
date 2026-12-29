#!/bin/bash
# Deletes everything that deploy.sh created in your AWS account, including the game's database.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/common.sh"
need aws
account=$(aws sts get-caller-identity --query Account --output text) || fail "No AWS credentials. Set AWS_PROFILE or sign in first."

echo "This deletes '$NAME' from AWS account $account, region $AWS_REGION: the Amplify app with its database and all"
echo "player accounts, the pipeline with its bucket and all builds, the Device Farm project, and the signing key."
echo "It cannot be undone, except for the signing key, which can be restored for 7 days."
read -r -p "Type $NAME to confirm: " answer
[ "$answer" = "$NAME" ] || fail "Nothing was deleted."

"$here/stop.sh"
left=0
problem() { echo "  Not deleted: $*" >&2; left=1; }

echo "Deleting the Amplify app"
aws amplifygen3 app delete --app "$NAME" --yes || problem "the Amplify app $NAME"

echo "Deleting the pipeline"
if bucket=$(stack_bucket 2>/dev/null); then
  # The bucket keeps old versions, and CloudFormation deletes only an empty bucket.
  while :; do
    batch=$(aws s3api list-object-versions --bucket "$bucket" --max-items 500 --output json \
      --query '{Objects: [Versions, DeleteMarkers][] | [?Key].{Key: Key, VersionId: VersionId}, Quiet: `true`}')
    case $batch in *'"Key"'*) aws s3api delete-objects --bucket "$bucket" --delete "$batch" >/dev/null ;; *) break ;; esac
  done
  aws cloudformation delete-stack --stack-name "$NAME"
  aws cloudformation wait stack-delete-complete --stack-name "$NAME" || problem "the CloudFormation stack $NAME"
fi

echo "Deleting the Device Farm project"
project=$(device_farm_project)
if [ "$project" != null ]; then
  # A session that has just ended can block this for a minute.
  for try in 1 2 3 4 5 6 7 8; do
    aws devicefarm delete-project --arn "$project" 2>/dev/null && break
    [ "$try" -lt 8 ] || problem "the Device Farm project $NAME"
    sleep 15
  done
fi

echo "Deleting the signing key"
aws secretsmanager delete-secret --secret-id "$NAME/upload-key" --recovery-window-in-days 7 >/dev/null || problem "the secret $NAME/upload-key"

[ "$left" = 0 ] || fail "Some resources are left. Run ./delete.sh again, or delete them in the console."
rm -rf "$state"
echo "Done. The app's logs stay in CloudWatch Logs under /aws/amplifygen3/$NAME/."
