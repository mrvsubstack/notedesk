# NoteDesk

**Schedule your Substack Notes from a queue, see which platform brings paying readers, and keep it all on your own computer.**

Free and open source (MIT). No account, no server, no AI required.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/dashboard-dark.png">
  <img alt="The NoteDesk dashboard: latest Note, readers, impressions per day, insights, and six key numbers. Sample data." src="docs/dashboard-light.png">
</picture>

<sub>The dashboard with sample data. Your own numbers stay on your computer.</sub>

- **Notes queue:** write Notes as simple text files, approve them, and schedule them into Substack's own scheduler: one Note with two clicks, or up to 10 at once with **Schedule all approved**.
- **Your formatting kept:** bold hook, one paragraph per line, prompts in quote blocks, long prompts in code blocks, your link last, your image attached.
- **Dashboard:** a big-screen view of your best Note of the week, impressions per day and plain-English insights, plus free and paid subscribers, monthly revenue, every Note's likes, restacks, replies, impressions and link clicks, where it was seen and who saw it, your queue, and the money funnel, on one page.
- **Review cards:** 1, 3 and 7 days after each Note, a card says whether it beat your usual Note: *went viral* (5× your usual), *do more like this*, *about usual*, or *rework or drop*.
- **Conversations:** new comments on your Notes and posts, the ones you haven't answered yet, and new DMs (typed into `data/inbox.json` until the Inbox tab ships: `{"date": "2026-12-01", "new": 4, "unanswered": 1}`).
- **Money from Notes:** the revenue, paid and free subscribers and new followers Substack credits to each Note (its View stats cards), so the best Note of the week is the one that made money first. Next to it, Stripe's new and lost paid members this week and the money they add or take away, per currency.
- **Feed it to Claude:** every dashboard update writes `data/claude-brief.md`, the week in plain text (best Note, verdicts, comments to answer, money per currency). Click **Copy for Claude** on the page, or point Claude Code at the file.
- **Money funnel:** posts → reach → free sign-ups → paid members → monthly revenue, platform by platform.
- **Safe by design:** nothing posts without your click, it checks you're on the right account first, and your login never leaves your browser.

Inspired by [Maitian](https://github.com/CzzzzzzJ/mdldm-maitian) by Maidang (@czzzzzzJ_): a tool fills in the post, a human clicks publish. No Maitian code is used here.

## What you need
- Google Chrome
- Python 3.9 or newer (Macs with developer tools have it; otherwise [python.org](https://www.python.org/downloads/))
- A Substack account

## Try it in demo mode first (2 minutes)
Demo mode shows sample Notes and never sends anything to Substack.

1. Download this folder (Code → Download ZIP) and unzip it.
2. In a terminal, inside the folder:
   ```bash
   python3 hub/queue_server.py --demo
   ```
3. In Chrome, open `chrome://extensions`, turn on **Developer mode** (top right), click **Load unpacked**, and pick the `extension` folder.
4. Open any substack.com page, click the NoteDesk icon in the toolbar, and click **Schedule this Note** twice on a sample. It tells you what it would have done.

## Set it up for real
1. Copy `config.example.json` to `config.json` and fill in:
   - `expected_handle`: your Substack handle without the @ (from your profile link, substack.com/@handle). NoteDesk refuses to schedule on any other account.
   - `image_url`: optional. A public https link to an image added to every Note. Leave it empty for text-only Notes.
   - `timezone`: the timezone you write times in, like `America/New_York` or `Europe/London`.
   - `substack_url`: your publication's address, used for tagged links.
2. Put Notes in the `queue` folder, one file per Note:
   ```markdown
   ---
   when: 2026-12-10 07:00
   status: approved
   ---
   **The hook line, in bold**
   One paragraph per line. Substack adds the spacing.
   > a short prompt in a quote block
   - → a bullet
   https://yourname.substack.com/
   ```
   Long prompts go between two lines of three backticks. A Note is offered only when its status is `approved`. Add `image_url:` to the header to give one Note its own image.
3. Check everything:
   ```bash
   python3 hub/doctor.py
   ```
4. Start the queue (leave the window open while you schedule):
   ```bash
   python3 hub/queue_server.py
   ```
5. On a substack.com tab, open NoteDesk, click **Check setup**, then **Schedule this Note** twice on each Note you want to send. With two or more approved Notes, **Schedule all approved** sends the next 10 in time order, 5 seconds apart (`seconds_between`), and stops at the first error or when you click **Stop**. It also needs two clicks, and names the first and last date before it starts.

Each scheduled Note shows up in Substack under **Notes → Drafts** with its time. Its queue file changes to `status: scheduled`, and a line is added to `log.md`.

## Dashboard
While the queue runs, open **http://127.0.0.1:8790/dashboard** (or click **Dashboard** in the panel).

- **Note stats** (likes, restacks, replies) are collected every hour from your public profile while the queue runs. Run `python3 hub/stats.py` to collect once by hand. Comments are collected at the same time (`python3 hub/comments.py` by hand).
- **Impressions, link clicks, where each Note was seen** (feed, Notes tab, profile, search…) **and who saw it** (followers, subscribers, new people) come from Substack's own *View stats* page, which only you can see. The extension fetches them every hour in the background, even with the panel closed, as long as a substack.com tab is open and the queue is running. Once a day it also re-checks Notes up to 30 days old, because a paid subscriber or "Your Note made you $…" can arrive weeks after a Note posts. New Notes show "Stats will be available soon" in Substack for a while; the dashboard fills in when Substack does.
- **Free subscribers** are typed in weekly (Substack shows them only to the publication owner). The doctor reminds you when the number is over a week old.
- **Paid members and revenue** come from Stripe if you add a key (below).
- **Review cards** compare each Note with your other Notes at the same age. Score = likes + 2 × restacks + 2 × replies. They need at least 5 Notes of the same age to compare.

`python3 hub/dashboard.py --sample` shows the dashboard with made-up numbers. Your real `dashboard.html` and everything in `data/` stay on your computer.

## In the side panel
- **This week:** your best Note (money first), money and paid subscribers from Notes, comments waiting for your answer, impressions, and Notes going out today. **Copy for Claude** copies the week as plain text.
- **Badge:** the toolbar icon shows how many comments are waiting for your answer.
- **Money alerts:** a Chrome notification when a Note makes money or a paid subscriber: "💰 Your Note made you $8 and brought 1 new paid subscriber". Click it to open the Note. Old results are never announced: the first run only remembers what's there.

After updating NoteDesk, open `chrome://extensions` and click the reload arrow on NoteDesk. Chrome asks once for the new permissions (alarms, notifications, storage).

## Money funnel
```bash
python3 hub/funnel.py --sample   # see how it looks with made-up numbers
python3 hub/funnel.py            # your own numbers -> funnel.html
```
Your own numbers come from:
- **Growth sources:** copy `growth_sources.example.json` to `data/growth_sources.json` and fill it from Substack → Stats → Growth sources (posts, reach, sign-ups and paid per platform).
- **Notes sent:** counted from `log.md`.
- **Stripe (optional):** paid members, monthly revenue and members won and lost. Create a *restricted* Stripe key with only **Subscriptions: Read**, and put it in `data/keys.env` as `STRIPE_API_KEY=rk_live_...` (or in that environment variable).

Revenue is shown per currency and never added across currencies. Coupons are taken off. Failed payments and members who cancelled at renewal are shown apart. Comped members aren't in Stripe, so they aren't counted.

`funnel.html` holds your real numbers, so it's git-ignored and stays on your computer. Only share `funnel-sample.html`.

## Tag your links
So Growth sources can tell platforms and posts apart:
```bash
python3 hub/tag_link.py x memory-audit
```
→ `https://yourname.substack.com/?utm_source=x&utm_medium=social&utm_campaign=memory-audit`

Use the tagged link anywhere outside Substack. Notes inside Substack don't need one.

## Read this first
- **Not an official API.** Substack has no public API for Notes. NoteDesk uses the same calls Substack's own Notes page makes, from your own signed-in tab, one Note at a time, with a pause between Notes and at most 10 per batch. Substack can change them at any time, and NoteDesk stops at the first error.
- **Pacing.** NoteDesk waits a few seconds between Notes (`seconds_between`). In our own use, Substack started refusing requests after about 60 Notes in 10 minutes.
- **Gentle reading.** Stats are read once an hour at most, one request at a time, and NoteDesk stops when Substack asks it to slow down.
- **Your data stays local.** There's no NoteDesk server. Your Substack login stays in Chrome, your Stripe key stays in `data/`, and your Notes and numbers stay in this folder.

## What's in the folder
| Path | What it is |
|---|---|
| `extension/` | the Chrome extension (side panel) |
| `hub/queue_server.py` | serves your approved Notes to the extension, on your computer only |
| `hub/note_format.py` | turns a Note file into Substack's layout |
| `hub/doctor.py` | checks your setup and says what to fix |
| `hub/stats.py` | collects your Notes' likes, restacks and replies, and reads the impressions the panel fetches |
| `hub/comments.py` | collects new comments on your Notes and posts, and which ones you haven't answered |
| `hub/dashboard.py` | builds the dashboard and review cards |
| `hub/funnel.py` | builds the money funnel page |
| `hub/tag_link.py` | makes tagged links |
| `demo/` | sample Notes for demo mode |

## Roadmap
- Inbox: read your Substack DMs, sort them, and draft replies you approve before sending.
- Pull Growth sources automatically instead of typing them.

## License
MIT. See [LICENSE](LICENSE).
