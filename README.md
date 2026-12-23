# Add to calendar module for HubSpot marketing emails

> [!WARNING]
> **Use at your own risk.** This code comes without any warranty or support. Always send yourself a test and click every button before you email real contacts. You are responsible for what you install in and send from your own HubSpot account.

A custom email module that adds calendar buttons to a drag-and-drop email.

| Button | How it works |
|---|---|
| Google Calendar | Link built from the module fields |
| Microsoft 365 | Link built from the module fields |
| Outlook.com | Link built from the module fields. Off by default. |
| Apple / Outlook desktop | Link to an `.ics` file that you upload to File Manager |

## Requirements

- Marketing Hub Professional or Enterprise, which HubSpot requires for custom email modules
- The [HubSpot CLI](https://developers.hubspot.com/docs/developer-tooling/local-development/hubspot-cli/install-the-cli), or access to Design Manager
- Python 3.9 or later, only if you use `make_ics.py`

## Install the module

```bash
hs cms upload add-to-calendar.module email-modules/add-to-calendar.module --account=<your-account>
```

- Check the account name before you run this. The CLI falls back to your default account.
- A new module went live right away in our test, even with `--cms-publish-mode=draft` (CLI 8.15.0).
- In the email editor, the module is under **Content → More**.

## Use the module

1. Drag **Add to calendar** into your email.
2. Fill in the title, start, end, location and description.
3. Pick an `.ics` file for the Apple / Outlook button. The button stays hidden without one.
4. Send yourself a test and click every button.

| Field | Good to know |
|---|---|
| End | Empty means one hour, or one day for an all-day event. A multi-day all-day event ends on its last day. |
| All-day event | Pick 12:00 as the time, so the date can't shift between time zones. |
| Description | Cut off at 300 characters in the Google and Microsoft links. |
| Intro text, button labels | Override them per email, in any language. |
| Testing → Show link details | Shows the stored times and every link. Only visible in the editor. |

To change the default texts, edit the `text` block at the top of `module.html`.

## Create the .ics file

An email module can't create files, so the `.ics` file comes from somewhere else. You can save an event as `.ics` from a calendar app such as Outlook, or use `make_ics.py`:

```bash
python3 make_ics.py \
  --domain example.com --name product-webinar-2027-02-18 \
  --title "Product webinar" --timezone Europe/Brussels \
  --start "2027-02-18 14:00" --end "2027-02-18 15:00" \
  --location "Online" --description "A 45-minute tour of the new release."
```

This only writes `ics/product-webinar-2027-02-18.ics` to your computer. To upload it to File Manager as well:

1. Copy `.env.example` to `.env` and add a HubSpot token with the `files` or `files.write` scope.
2. Add `--apply --portal-id <your-account-id>` to the command.

The script stops if the token belongs to another account than `--portal-id`.

## When an event changes

- Update the module fields and the `.ics` file. They don't update each other.
- Rebuild the file with the same `--name` and raise `--sequence` by one.
- Emails that were already sent keep their old links and their old file.

## Known limits

- Google and Microsoft don't formally document these links, so test before a large send.
- HubSpot's click tracking makes links several times longer. Keep the location and description short.
- In the Gmail app on Android, the Google button can be slow or unreliable, because the link passes through several apps.
- Not tested yet: all-day events in a sent email, the layout in classic Outlook for Windows, and line breaks in the Microsoft links.

## Tests

```bash
python3 -m unittest discover tests
```

## Security

- Never commit `.env`. It is in `.gitignore`.
- Files uploaded with `--apply` are public to anyone with the link, but search engines are told not to index them.

## About

Built with Claude Code by [WVMA93](https://github.com/WVMA93). This is a community project, not affiliated with or supported by HubSpot, Google, Microsoft or Apple. Released under the [MIT License](LICENSE).
