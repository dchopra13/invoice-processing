# Putting the app online

You need about 20 minutes and three free accounts: Neon, Render and Google AI Studio. You will set three
private values, all typed only into Render's settings:

- `DATABASE_URL`: the address of your database, which includes its password
- `ACCESS_CODE`: the code that goes in the link you share
- `GEMINI_API_KEY`: your key from Google AI Studio, used to read invoices

Keep all three out of chat, email and GitHub. Button names may differ slightly if a provider has changed its screens.

## Before you start
Merge the working branch into `main` on GitHub. Render publishes only what is on `main`.

## Every time the code changes
1. Merge the working branch into `main`. Without this, a redeploy publishes the old version again.
2. In Render, check whether a new deploy has started. If not, choose **Manual Deploy**, then **Deploy latest commit**.
   To make this automatic, set **Auto-Deploy** to on under the service's **Settings**.
3. Wait for **Live**, then refresh the app.

If the starting vendors or orders changed, the app upgrades its database and resets the demo by itself, once.

## Part 1: Neon (the database)
1. Go to https://neon.com and sign up. Choose the **Free** plan.
2. Create a project:
   - Name: `invoice-processing`
   - Postgres version: leave as suggested
   - Region: **AWS Asia Pacific 1 (Singapore)**, to match Render below
3. On the project page, select **Connect**.
4. Make sure **Connection pooling** is on. The address should include `-pooler`.
5. Show the password if it is hidden, then copy the whole address. It starts with `postgresql://`.
6. Keep that page open for Part 3. You don't need to create any tables; the app does that.

## Part 2: Choose your access code
Use at least 12 characters: letters, digits, hyphens and underscores only. Don't reuse a password, because
this code will be visible in the link you share.

## Part 3: Render (the website)
1. Go to https://render.com and sign up with GitHub.
2. Select **New**, then **Web Service**.
3. Connect the `invoice-processing` repository. If it isn't listed, give Render access to it when asked.
4. Fill in:

   | Setting | Value |
   |---|---|
   | Name | Your choice; it becomes part of the web address |
   | Language | Python 3 |
   | Branch | `main` |
   | Region | Singapore (Southeast Asia) |
   | Root Directory | Leave blank |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --no-access-log` |
   | Instance Type | **Free** |

5. Under **Environment Variables**, add:

   | Name | Value |
   |---|---|
   | `DATABASE_URL` | The address copied from Neon |
   | `ACCESS_CODE` | The code you chose |
   | `GEMINI_API_KEY` | Your Gemini key |

6. Under **Advanced**, set **Health Check Path** to `/healthz`.
7. Select **Deploy Web Service** and wait until it shows **Live**.

`--no-access-log` stops the app writing your access link into its own logs.

## Part 4: Check it works
Your link is the Render address followed by `/?code=` and your code:

    https://YOUR-APP.onrender.com/?code=YOUR-CODE

1. Open the link. You should see the dashboard, and the code should vanish from the address bar.
2. Select **Reset demo**, then **Clear and reset**, to start clean.
3. Select **Process invoice**, then **Harbor Paper**. The reading takes a few seconds, then every check should pass.
4. Select **Review and decide**, enter a name and approve. PO-1001 should go from $1,080.00 to $0.00, with a note
   that the new balance was read back.
5. Process Harbor Paper again. It should need review, because the invoice number was already used.
6. In Render, choose **Manual Deploy**, then **Restart service**. Your invoices should still be in **Invoice history**.
7. Open the address without the code in a private window. You should be refused.

## If something goes wrong

| What you see | What to do |
|---|---|
| A long wait on first visit | Normal. The free app sleeps after 15 idle minutes and takes about a minute to wake |
| "Setup isn't finished" | The page says which setting is missing or unsuitable. Fix it in Render under **Environment** |
| "The database isn't responding correctly" | Copy the address from Neon again, checking it is complete and has no quotes or spaces |
| "That link doesn't work" | The code in the link doesn't match `ACCESS_CODE` |
| "Gemini refused the request" | Check `GEMINI_API_KEY` in Render, then select **Retry** on the invoice |
| "Gemini's free usage limit has been reached" | Wait a minute and retry. If it still fails, the daily limit is probably used up |
| "Waking the server" after pressing a button | Normal after a quiet spell. Your action is sent once the server answers |
| The deploy fails | Copy the last lines of the Render log into our chat, after checking they contain no password |

To change the access code, edit `ACCESS_CODE` in Render. Every older link stops working once it restarts.
