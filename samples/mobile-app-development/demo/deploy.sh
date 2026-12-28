#!/bin/bash
# Deploys the whole demo from this repository to your AWS account, then opens it on your computer:
#
#   1. the game's server, database and web version, on AWS Amplify
#   2. the release pipeline, which builds the Android app, runs the store checks and uploads the APK to Device Farm
#   3. the demo page, with the app on a real phone (start.sh)
#
#   ./deploy.sh          asks before it creates anything
#   ./deploy.sh --yes    does not ask
#
# Everything is created in US West (Oregon), because Device Farm runs only there. Run it again after you
# change the code. DEMO_NAME names all the resources (default: cloud-tomato-demo).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/common.sh"
sample=$(cd "$here/.." && pwd)
app="$sample/reference-project"

need aws adb node curl zip openssl devicefarm-connect
[ -f "$app/amplify.jsonc" ] && [ -f "$sample/pipeline/pipeline.yml" ] || fail "This script needs the folders reference-project, checks and pipeline next to it."
aws amplifygen3 help >/dev/null 2>&1 || fail "This AWS CLI has no 'aws amplifygen3' commands. Update to 2.43.0 or later."
account=$(aws sts get-caller-identity --query Account --output text) || fail "No AWS credentials. Set AWS_PROFILE or sign in first."

cat <<TEXT
This creates '$NAME' in AWS account $account, region $AWS_REGION: an Amplify app, a CodePipeline
pipeline with its S3 bucket and roles, a signing key in Secrets Manager and a Device Farm project.
It takes about 20 minutes. At the end a real phone starts, which costs \$0.17 a minute until you stop it.
TEXT
if [ "${1:-}" != --yes ]; then
  read -r -p "Continue? [y/N] " answer
  [ "$answer" = y ] || [ "$answer" = Y ] || exit 1
fi
mkdir -p "$state"

echo "[1/4] Deploying the game's server, database and web version"
(cd "$app" && aws amplifygen3 deploy --app "$NAME" --env preview --yes) 2>&1 | tee "$state/amplify.log"
# Amplify chooses the address, and can add a suffix to the app's name in it, so ask for it.
url=$(aws amplifygen3 env get --app "$NAME" --env preview --query Url --output text) || url=
case $url in https://*) ;; *) fail "Amplify returned no URL for the preview environment. See $state/amplify.log." ;; esac

echo "[2/4] Creating the release pipeline"
project=$(device_farm_project)
if [ "$project" = null ]; then
  project=$(aws devicefarm create-project --name "$NAME" --query project.arn --output text)
fi
if key=$(aws secretsmanager describe-secret --secret-id "$NAME/upload-key" --query ARN --output text 2>/dev/null); then
  aws secretsmanager restore-secret --secret-id "$key" >/dev/null # in case delete.sh scheduled its deletion
else
  key=$(bash "$sample/pipeline/create-upload-key.sh" "$NAME/upload-key" "AnyCompany")
fi
aws cloudformation deploy --stack-name "$NAME" --template-file "$sample/pipeline/pipeline.yml" --capabilities CAPABILITY_IAM \
  --no-fail-on-empty-changeset --parameter-overrides AppServerUrl="$url" KeystoreSecretArn="$key" DeviceFarmProjectArn="$project"
bucket=$(stack_bucket)

echo "[3/4] Building the Android app and running the store checks (10 to 15 minutes)"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/app"
tar -C "$app" --exclude ./node_modules --exclude ./dist --exclude ./server-dist --exclude ./.amplify --exclude ./.expo --exclude ./android --exclude ./ios -cf - . | tar -C "$work/app" -xf -
cp -R "$sample/checks" "$sample/pipeline" "$work/app/release/"
(cd "$work/app" && zip -qr ../app.zip .)
aws s3 cp "$work/app.zip" "s3://$bucket/source/app.zip" --only-show-errors
run=$(aws codepipeline start-pipeline-execution --name "$NAME" --query pipelineExecutionId --output text)
console="https://$AWS_REGION.console.aws.amazon.com/codesuite/codepipeline/pipelines/$NAME/view?region=$AWS_REGION"
echo "Pipeline: $console"
minutes=0
while :; do
  # The build's status in this run: InProgress, Succeeded or Failed. A network error is tried again.
  status=$(aws codepipeline list-action-executions --pipeline-name "$NAME" --filter pipelineExecutionId="$run" --max-items 20 \
    --query "actionExecutionDetails[?stageName=='BuildAndCheck'] | [0].status" --output json | tr -d '"') || status=
  case $status in Succeeded) break ;; Failed | Abandoned) fail "The build or a Google Play check failed. Open the pipeline above to read the log." ;; esac
  [ "$minutes" -lt 60 ] || fail "The build has not finished after an hour. Look at the pipeline above."
  sleep 60
  minutes=$((minutes + 1))
  echo "  $minutes min"
done
upload=$(aws devicefarm list-uploads --arn "$project" --type ANDROID_APP --output json \
  --query "sort_by(uploads[?starts_with(name, 'app-') && status=='SUCCEEDED'], &created)[-1].arn" | tr -d '"')
[ "$upload" != null ] || fail "The APK is not in the Device Farm project."
printf '%s\n' "APP_URL='$url'" "UPLOAD='$upload'" "PIPELINE_URL='$console'" > "$state/demo"
echo "Web version of the game: $url"
echo "The pipeline now waits for your approval. Try the app on the phone before you decide."

echo "[4/4] Starting the phone and the demo page"
rm -rf "$work"
exec "$here/start.sh"
