#!/bin/zsh
# Daily run on the owner's Mac, started by launchd (see README). Uses private/local.env.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "${0:A:h}/.." || exit 1
print "== $(date '+%Y-%m-%d %H:%M')"

# After waking up the Mac may need a moment to get online.
for _ in {1..30}; do
  curl -sfI --max-time 10 https://ayush-kmr.github.io/jobradar-india-site/ >/dev/null && break
  sleep 10
done

out=$(caffeinate -i uv run --env-file private/local.env python -m agent.run 2>&1)
code=$?
print -r -- "$out"
added=$(print -r -- "$out" | sed -nE 's/^summary:.*added_to_sheet=([0-9]+).*/\1/p')
if [[ $code -ne 0 || $out == *"Setup incomplete"* ]]; then text="The run failed. Ask Claude to check the log."
elif [[ $out == *stopped_ai_unavailable* ]]; then text="${added:-0} new jobs. ChatGPT was unavailable or at its limit; the rest wait for the next run."
else text="${added:-0} new jobs in the sheet."; fi
osascript -e "display notification \"$text\" with title \"Job agent\"" || true
exit $code
