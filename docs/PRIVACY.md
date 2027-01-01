# Privacy note: the optional anonymous "first score completed" count

AIM Deploy runs on your machine. Apart from live judge calls you choose to make, which send text to the provider you pick, it sends nothing anywhere, with one exception that you must turn on yourself: an optional anonymous count, sent at most once, after the first score is completed on an install. This count is **off by default**.

## What AIM Deploy asks

The first time you score from a terminal, or the first time you open the local app in a browser, AIM Deploy asks:

> May AIM Deploy send one anonymous count after the first score is completed on this install?

The question shows the exact message that would be sent. No is the default. On the command line, pressing Enter, or any answer other than `yes`, means no. In the local app, the No and Yes buttons look the same, No has the keyboard focus, and closing the question or pressing Escape means no.

If the run is not interactive (for example, a script, a pipe, a continuous integration system, or any run where no terminal is attached), AIM Deploy does not ask and sends nothing.

## What is sent

If, and only if, you said yes, AIM Deploy sends one message, once, after the first score is completed on this install:

```json
{"event": "first_score_completed", "version": "<AIM Deploy version>"}
```

Nothing else is sent. In particular, AIM Deploy does not send:

- your text, ratings, orders, results or scores;
- keys, model names, judge names or pack names;
- an install id, a user id, a device id or a cookie;
- host names, file paths, or the operating system.

## What the server keeps

The receiving server adds 1 to a counter for the day (UTC) and the AIM Deploy version. It keeps only these counts. It reads only the message and the two headers needed to accept it (Content-Type and Content-Length). It does not read or store your IP address or any other request header, and it writes no request logs. Like any internet connection, the message carries your network (IP) address. The counting server runs on Cloudflare, which handles the connection and may process that address briefly to deliver the message and protect the service, under Cloudflare's own terms. XLNC's counting code does not read, store or log it. XLNC LLC runs this service; see xlnc.co/privacy for how to contact us.

Because no install id is sent, the count is a count of messages, not of people. If a message is lost, it is not sent again, so the total can be a little low. XLNC uses the counts only to see how many installs reach a first score.

## Turning it on or off

From the top of the clone:

```
python3 -B -m aim.deploy.tools.telemetry status
python3 -B -m aim.deploy.tools.telemetry on
python3 -B -m aim.deploy.tools.telemetry off
```

In the local app, open **Help**, then **Privacy**, and use **Turn the anonymous count on** or **Turn the anonymous count off**.

Two environment variables always keep it off, whatever the saved answer:

- `AIM_DEPLOY_TELEMETRY=0`
- `DO_NOT_TRACK=1`

It is also off, with no question, when a continuous integration variable such as `CI` is set.

## Where the answer is kept

The answer, and whether the count was sent, are kept in one local file: `~/.aim-deploy/telemetry.json` (or `AIM_DEPLOY_HOME/telemetry.json` when `AIM_DEPLOY_HOME` names a folder). It holds only the answer (yes or no), whether the question was asked, and whether the count was sent. Delete the file to return to the default, off, and be asked again.

## How it behaves

- The count is sent in the background, with a timeout of 2 seconds. A failure, a timeout or no network connection is silent and never changes, delays past that timeout, or fails a run.
- It is sent at most once per install.
- Scoring never depends on it. If you say no, AIM Deploy works exactly the same.
