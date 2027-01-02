# Calendar subscriptions

A calendar subscription is a live, read-only iCalendar feed. It is useful when you want trip events in another calendar app and want that app to refresh from Partiu over time. This is separate from downloading a static `.ics` file: a download is a snapshot and does not update.

## Create a subscription

In Partiu, open **Settings → Calendar subscriptions** and create a subscription with a name, scope, and filters. Choose one of four scopes: all trips you own and accepted collaborator shares; trips you own; trips shared with you; or one specific trip you can currently access. New subscriptions include flights, timed stay check-in and check-out reminders, ground transport segments, rentals, booked activities, completed activities, and the trip overview. **Hotel stay banner (all-day)** is off by default. Enable it to add an all-day property span, or select it without **Stay check-in and check-out** to get only that span. With both selected, the feed includes timed reminders and the all-day span. A stay without clock times has separate all-day check-in and check-out markers when only **Stay check-in and check-out** is selected. **Trip banner (all-day)** adds the all-day trip date range. Booked and completed activities are separate and enabled by default. Completed activities may include checked items from earlier day checklists, even when those entries were not booked. Subscription events contain no alarms.

These are the defaults for new subscriptions. The change keeps the same subscription URL. Existing subscriptions retain their selected filters, so an existing stay selection no longer includes a property banner unless **Hotel stay banner (all-day)** is enabled. Existing feeds do not gain the new default **Trip banner (all-day)** automatically.

Copy the generated URL when it is displayed. Partiu shows the full URL once because its random token grants access to the feed. Store it as carefully as a password; anyone who has it can read the feed. User-authored subscription names and trip, activity, and location names may contain sensitive details and can appear in the feed.

Paste the URL into your calendar app using its option to subscribe to a calendar from a URL. Choose **subscribe**, not import/upload, so the client can refresh the feed. Menu labels can vary by version:

- **Google Calendar (web):** beside Other calendars choose **Add other calendars → From URL**, paste the URL, then add it. Google documents URL subscriptions in [Subscribe to someone else’s calendar](https://support.google.com/calendar/answer/37100).
- **Apple Calendar on Mac:** choose **File → New Calendar Subscription**, enter the URL, then subscribe. See [Apple’s subscription instructions](https://support.apple.com/guide/calendar/share-calendars-icl32362/mac).
- **Outlook on the web:** choose **Add calendar → Subscribe from web**, enter the URL, and import/save the subscription. See [Microsoft’s instructions](https://support.microsoft.com/en-us/outlook/import-or-subscribe-to-a-calendar-in-outlook-com-or-outlook-on-the-web).
- **Thunderbird:** create a new calendar, choose **On the Network**, enter the URL as the location, find calendars, and subscribe. See [Mozilla’s instructions](https://support.mozilla.org/en-US/kb/creating-new-calendars).

Clients control when they refresh, so changes may not appear immediately. Google Calendar in particular refreshes subscribed URL calendars on its own schedule. Partiu does not send calendar update notifications. If the URL is lost, it cannot be displayed again. Regenerate its token in Settings, then add the new URL to your calendar app.

## What the feed contains

The feed includes the selected kinds of reservations and dated planner activities with booked or done status. Booked activities and completed activities have separate filters; completed activities may include checked items from earlier day checklists. Known planner time zones come from the item's coordinates first, then from matching same-trip day stops or a stay covering that date. A missing or conflicting zone leaves the planner time floating. Known reservation instants are represented in UTC in the feed. This does not change the existing per-trip static `.ics` download, which continues to export event times in the local time of each place.

## Access and revocation

A subscription URL is a bearer secret: possession is sufficient to read its feed, without signing in. Every refresh checks the subscription owner’s current trip ownership and accepted collaborator shares. If access to an individual trip is lost, that trip's events are removed while the URL remains valid. In a wider feed, only the events for trips whose access was lost are removed. If access is restored, the same subscription URL includes the trip again. No notifications are sent when events change or when access changes.

You can rotate a token or revoke a subscription from its settings. Rotation invalidates the old URL, so update the URL in each calendar client. Revocation also invalidates it. Calendar clients may retain previously downloaded events or cached feed data. Remove the subscription from each client if you no longer want to see its events. Refresh timing and retained copies are controlled by the client.

Use HTTPS for the subscription URL. Hosted calendar services such as Google Calendar need to be able to reach it over the internet; a desktop calendar that can reach your private server can use its private URL. A reverse proxy must forward `/api/calendar-feeds/` without requiring SSO or cookies. There is no background refresh scheduler in Partiu; calendar providers fetch the URL on their own schedules. Treat proxy and application access logs as sensitive: redact subscription tokens and feed paths, and avoid sharing full URLs in diagnostics.
