#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || -z "$1" ]]; then
  echo "usage: pr-watch.sh <PR number or URL>" >&2
  exit 2
fi

for tool in gh jq timeout; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "error: $tool not found" >&2
    exit 2
  fi
done

export GH_PROMPT_DISABLED=1 LC_ALL=C
if mount | grep -F ' on /Volumes/git ' >/dev/null; then
  scratch="$(mktemp -d /Volumes/git/scratch/land-watch-XXXXXX)"
else
  scratch="$(mktemp -d)"
fi
trap 'rm -rf "$scratch"' EXIT
deadline=$((SECONDS + 1800))

gh_read() {
  local remaining=$((deadline - SECONDS))
  if (( remaining <= 0 )); then
    echo "error: observation timed out; run pr-watch.sh again" >&2
    return 124
  fi
  if (( remaining > 60 )); then remaining=60; fi
  timeout --kill-after=5s "${remaining}s" gh "$@"
}

fields=number,url,headRefOid,mergeable,mergeStateStatus,isDraft,state
initial="$(gh_read pr view "$1" --json "$fields")"
url="$(jq -r .url <<<"$initial")"
repo="$(cut -d/ -f4-5 <<<"$url")"
number="$(jq -r .number <<<"$initial")"
head_sha="$(jq -r .headRefOid <<<"$initial")"
owner="${repo%%/*}"
name="${repo#*/}"

read_checks() {
  if gh_read pr checks "$number" -R "$repo" \
    --json name,state,bucket,link,workflow >"$scratch/checks.json" 2>"$scratch/checks.err"; then
    return
  fi
  if grep -q '^no checks reported on the ' "$scratch/checks.err"; then
    printf '[]\n' >"$scratch/checks.json"
  else
    cat "$scratch/checks.err" >&2
    return 1
  fi
}

read_feedback() {
  gh_read api --paginate "repos/$repo/pulls/$number/reviews?per_page=100" \
    | jq -s 'add // []' >"$scratch/reviews.json"
  gh_read api --paginate "repos/$repo/issues/$number/comments?per_page=100" \
    | jq -s 'add // []' >"$scratch/comments.json"
  query="$(cat <<'GRAPHQL'
    query($owner:String!, $name:String!, $number:Int!, $endCursor:String) {
      repository(owner:$owner, name:$name) {
        pullRequest(number:$number) {
          reviewThreads(first:100, after:$endCursor) {
            nodes { id isResolved isOutdated path line comments(first:100) {
              totalCount nodes { id body url author { login } }
            } }
            pageInfo { hasNextPage endCursor }
          }
        }
      }
    }
GRAPHQL
)"
  gh_read api graphql --paginate -f owner="$owner" -f name="$name" -F number="$number" -f query="$query" | jq -s '[.[].data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)]' \
      >"$scratch/threads.json"
}

recent='[]'
cursor_args=(-F cursor=null)
while :; do
  query="$(cat <<'GRAPHQL'
    query($owner:String!, $name:String!, $cursor:String) {
      repository(owner:$owner, name:$name) {
        pullRequests(states:MERGED, first:100, after:$cursor, orderBy:{field:UPDATED_AT,direction:DESC}) {
          nodes { number mergedAt updatedAt commits(last:1) {
            nodes { commit { statusCheckRollup { contexts(first:1) { totalCount } } } }
          } }
          pageInfo { hasNextPage endCursor }
        }
      }
    }
GRAPHQL
)"
  page="$(gh_read api graphql -f owner="$owner" -f name="$name" "${cursor_args[@]}" -f query="$query")"
  recent="$(jq --argjson previous "$recent" '$previous + .data.repository.pullRequests.nodes | sort_by(.mergedAt) | reverse | .[:5]' <<<"$page")"
  if jq -e --argjson recent "$recent" '
    .data.repository.pullRequests as $p | ($p.pageInfo.hasNextPage | not)
    or (($recent | length) == 5 and $p.nodes[-1].updatedAt <= $recent[-1].mergedAt)' <<<"$page" >/dev/null; then
    break
  fi
  cursor_args=(-f "cursor=$(jq -r .data.repository.pullRequests.pageInfo.endCursor <<<"$page")")
done

read_checks
if jq -e 'length == 0' "$scratch/checks.json" >/dev/null; then
  if jq -e 'any(.[]; any(.commits.nodes[]?; (.commit.statusCheckRollup.contexts.totalCount // 0) > 0))' <<<"$recent" >/dev/null; then
    registration_deadline=$((SECONDS + 300))
    if (( registration_deadline > deadline )); then registration_deadline=$deadline; fi
    while jq -e 'length == 0' "$scratch/checks.json" >/dev/null; do
      remaining=$((registration_deadline - SECONDS))
      if (( remaining <= 0 )); then
        echo "error: expected checks did not register; run pr-watch.sh again" >&2
        exit 75
      fi
      if (( remaining > 30 )); then remaining=30; fi
      echo "Waiting $remaining seconds for checks to register" >&2
      sleep "$remaining"
      read_checks
    done
  else
    echo "No checks in current or recent PRs; waiting 60 seconds before reading again" >&2
    sleep 60
    read_checks
  fi
fi

watch_status=0
watch_limit=$((deadline - SECONDS))
if (( watch_limit <= 0 )); then exit 124; fi
if (( watch_limit > 1200 )); then watch_limit=1200; fi
if jq -e 'length > 0' "$scratch/checks.json" >/dev/null; then
  timeout --kill-after=5s "${watch_limit}s" gh pr checks "$number" -R "$repo" --watch >&2 || watch_status=$?
fi
if (( watch_status != 0 && watch_status != 1 )); then
  echo "error: checks watch exited with $watch_status; run pr-watch.sh again" >&2
  exit "$watch_status"
fi

printf '[]\n' >"$scratch/bots.json"
while read -r prior; do
  gh_read api --paginate "repos/$repo/pulls/$prior/reviews?per_page=100" \
    | jq -s '[.[][] | select(.user.type == "Bot" or (.user.login // "" | endswith("[bot]"))) | .user.login]' \
      >"$scratch/pr-bots.json"
  jq -s 'add | unique' "$scratch/bots.json" "$scratch/pr-bots.json" >"$scratch/bots-next.json"
  mv "$scratch/bots-next.json" "$scratch/bots.json"
done < <(jq -r '.[].number' <<<"$recent")

printf '[]\n' >"$scratch/reviews.json"
if jq -e 'length > 0' "$scratch/bots.json" >/dev/null; then
  gh_read api --paginate "repos/$repo/pulls/$number/reviews?per_page=100" \
    | jq -s 'add // []' >"$scratch/reviews.json"
fi
bot_timed_out=false
bot_deadline=$((SECONDS + 600))
if (( bot_deadline > deadline )); then bot_deadline=$deadline; fi
while ! jq -e --slurpfile bots "$scratch/bots.json" '
  [.[] | .user.login] as $seen
  | ($bots[0] - $seen | length) == 0' "$scratch/reviews.json" >/dev/null; do
  remaining=$((bot_deadline - SECONDS))
  if (( remaining <= 0 )); then
    bot_timed_out=true
    break
  fi
  if (( remaining > 20 )); then remaining=20; fi
  sleep "$remaining"
  saved_deadline=$deadline
  deadline=$bot_deadline
  if ! gh_read api --paginate "repos/$repo/pulls/$number/reviews?per_page=100" \
    | jq -s 'add // []' >"$scratch/reviews.json"; then
    if (( SECONDS >= bot_deadline )); then
      bot_timed_out=true
      deadline=$saved_deadline
      break
    fi
    exit 1
  fi
  deadline=$saved_deadline
done

read_checks
read_feedback
final="$(gh_read pr view "$number" -R "$repo" --json "$fields")"
if [[ "$(jq -r .headRefOid <<<"$final")" != "$head_sha" ]]; then
  echo "error: PR head changed during observation; run pr-watch.sh again" >&2
  exit 75
fi
if jq -e 'any(.[]; .bucket == "pending")' "$scratch/checks.json" >/dev/null; then
  echo "error: checks are pending; run pr-watch.sh again" >&2
  exit 75
fi
if [[ "$(jq -r .state <<<"$final")" == OPEN ]] \
  && [[ "$(jq -r .mergeable <<<"$final")" == UNKNOWN ]]; then
  echo "error: mergeability is unknown; run pr-watch.sh again" >&2
  exit 75
fi
if (( watch_status == 1 )) && jq -e 'all(.[]; .bucket != "fail" and .bucket != "cancel")' "$scratch/checks.json" >/dev/null; then
  echo "error: checks watch failed without a failed check; run pr-watch.sh again" >&2
  exit 1
fi

jq -n --argjson pr "$final" --arg repo "$repo" --argjson botTimedOut "$bot_timed_out" \
  --slurpfile checks "$scratch/checks.json" --slurpfile reviews "$scratch/reviews.json" \
  --slurpfile comments "$scratch/comments.json" --slurpfile threads "$scratch/threads.json" \
  --slurpfile bots "$scratch/bots.json" '
  ($checks[0] | any(.[]; .bucket == "fail" or .bucket == "cancel")) as $failed
  | ($reviews[0] | map(select((.body // "" | length) > 0 or .state == "CHANGES_REQUESTED"))) as $feedback
  | {
    conclusion: (if $pr.mergeable == "CONFLICTING" or $pr.mergeStateStatus == "DIRTY" then "CONFLICT"
      elif $failed then "CI_FAILED"
      elif ($feedback | length) > 0 or ($comments[0] | length) > 0 or ($threads[0] | length) > 0 then "HAS_COMMENTS"
      elif ($checks[0] | length) == 0 then "NO_CHECKS" else "GREEN_QUIET" end),
    repo: $repo, number: $pr.number, url: $pr.url, headSha: $pr.headRefOid,
    state: $pr.state, isDraft: $pr.isDraft, mergeable: $pr.mergeable, mergeStateStatus: $pr.mergeStateStatus,
    botTimedOut: $botTimedOut, expectedBots: $bots[0], checks: $checks[0],
    reviews: [$feedback[] | {id, author: .user.login, state, headSha: .commit_id, body, url: .html_url}],
    comments: [$comments[0][] | {id, author: .user.login, body, url: .html_url}],
    threads: $threads[0]
  }'
