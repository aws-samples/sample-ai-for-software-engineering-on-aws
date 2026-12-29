# Shared by the scripts in this folder.
export AWS_REGION=us-west-2 AWS_PAGER="" # Device Farm runs in US West (Oregon) only
NAME=${DEMO_NAME:-cloud-tomato-demo}
state="${XDG_CACHE_HOME:-$HOME/.cache}/$NAME"

fail() { echo "$*" >&2; exit 1; }
need() {
  for tool in "$@"; do
    command -v "$tool" >/dev/null || fail "$tool is not installed or not on the PATH. See README.md."
  done
}
# For lists: with text output the AWS CLI applies --query to each page of results, with JSON to all of them.
device_farm_project() { aws devicefarm list-projects --query "projects[?name=='$NAME'].arn | [0]" --output json | tr -d '"'; }
stack_bucket() { aws cloudformation describe-stacks --stack-name "$NAME" --query "Stacks[0].Outputs[?OutputKey=='Bucket'].OutputValue" --output text; }
