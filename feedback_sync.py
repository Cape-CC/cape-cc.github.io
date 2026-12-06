"""Copy new site feedback from the Google Form's responses sheet into GitHub Issues.

The feedback button on the site posts to a Google Form. Its responses sheet is published as CSV;
that link is kept as the repository secret FEEDBACK_CSV (never in the page). Each new row becomes
one issue with the label "feedback". data/feedback.json remembers how many rows were copied.
Without the secret this script does nothing. A failure here never fails the snapshot run.
"""
import csv, io, json, os, sys, urllib.request

STATE = os.path.join("data", "feedback.json")
MAX_PER_RUN = 10   # a burst of spam can't flood the issue list


def save(rows):
    with open(STATE, "w") as f:
        json.dump({"rows": rows}, f)
        f.write("\n")


def main():
    url, token, repo = os.environ.get("FEEDBACK_CSV"), os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (url and token and repo):
        print("Feedback: no FEEDBACK_CSV secret, skipped.")
        return
    with urllib.request.urlopen(url, timeout=30) as r:
        rows = list(csv.reader(io.StringIO(r.read().decode("utf-8"))))[1:]   # first row = column names
    try:
        seen = json.load(open(STATE)).get("rows", 0)
    except (OSError, ValueError):
        seen = 0
    done, made = seen, 0
    for row in rows[seen:seen + MAX_PER_RUN]:
        done += 1
        if len(row) < 2 or not row[1].strip():
            continue
        when, text = row[0], row[1].strip()[:3000].replace("@", "@​")   # no accidental @mentions
        first = text.split("\n", 1)
        head = first[0][:80]
        msg = first[1].strip() if len(first) > 1 else ""
        title = "Feedback " + head.split(" · ")[0] + (": " + msg.splitlines()[0][:60] if msg else "")
        body = "Sent with the feedback button on the site (" + when + ").\n\n" + head + "\n\n" + "\n".join("> " + l for l in (msg or text).splitlines())
        req = urllib.request.Request("https://api.github.com/repos/" + repo + "/issues", method="POST",
                                     data=json.dumps({"title": title, "body": body, "labels": ["feedback"]}).encode(),
                                     headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
        urllib.request.urlopen(req, timeout=30).close()
        made += 1
        save(done)
        print("Feedback: issue made for row", done)
    if done != seen:
        save(done)
    print("Feedback:", done - seen, "new row(s),", made, "issue(s).")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:   # never fail the run for feedback
        print("Feedback sync failed:", e, file=sys.stderr)
