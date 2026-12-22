# Moon Mining

An Alliance Auth app for tracking moon extractions and scouting new moons.

[![release](https://img.shields.io/pypi/v/aa-moonmining?label=release)](https://pypi.org/project/aa-moonmining/)
[![python](https://img.shields.io/pypi/pyversions/aa-moonmining)](https://pypi.org/project/aa-moonmining/)
[![django](https://img.shields.io/pypi/djversions/aa-moonmining?label=django)](https://pypi.org/project/aa-moonmining/)
[![CI/CD Pipeline](https://github.com/AllianceAuth-Apps/aa-moonmining/actions/workflows/ci-cd.yaml/badge.svg)](https://github.com/AllianceAuth-Apps/aa-moonmining/actions/workflows/ci-cd.yaml)
[![codecov](https://codecov.io/github/AllianceAuth-Apps/aa-moonmining/graph/badge.svg?token=D7eoz4PH8U)](https://codecov.io/github/AllianceAuth-Apps/aa-moonmining)
[![license](https://img.shields.io/badge/license-MIT-green)](https://github.com/AllianceAuth-Apps/aa-moonmining#MIT-1-ov-file)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit&logoColor=white)](https://github.com/pre-commit/pre-commit)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![chat](https://img.shields.io/discord/790364535294132234)](https://discord.gg/zmh52wnfvM)

## Contents

- [Member mining dashboard](#member-mining-dashboard)
- [Features](#features)
- [Alliance Auth 6 integration](#alliance-auth-6-integration)
- [Installation](#installation)
- [User manual](#user-manual)
- [Permissions](#permissions)
- [Settings](#settings)
- [Management Commands](#management-commands)
- [FAQ](#faq)
- [History](#history)
- [Change Log](CHANGELOG.md)

## Features

- Upload survey scans and research your moon database
- Monitor active extractions from your refineries
- Price estimates for potential monthly income of moons and for extractions
- Mining ledger per extraction
- Reports (e.g. potential total income of all owned moons)
- Tool for mass importing moon scans from external sources

> [!TIP]
> If you like to see all extraction events in a calendar view please consider checking out the amazing app [Allianceauth Opcalendar](https://gitlab.com/paulipa/allianceauth-opcalendar), which is fully integrated with **Moon Mining**.

## Highlights

### Research your moon database

Build your own moon database from survey inputs and find the best moons for you.
The moon rarity class and value are automatically calculated from your survey input.

![moons](https://i.imgur.com/kxjuPNN.png)

See the exact ore makeup of this moon on the details page.

![moons](https://i.imgur.com/qrLGHZb.png)

Note that you can also see on this list which moons you already own.
In addition an extraction button is visible, when an extraction is active for a particular moon.

### Manage extractions

After you added your corporation you can see which moons you own and see upcoming and past extractions:

![moons](https://i.imgur.com/earsLke.png)

You can also review the extraction details, incl. which ore qualities you got.

![moons](https://i.imgur.com/mt9eyNN.png)

### Mining ledger

See what has been minded from an extraction in the mining ledger:

![Mining Ledger](https://i.imgur.com/mQen9Y8.png)

### Reports

Check out the reporting section for detail reports on your operation,
e.g. Breakdown by corporation and moon of your potential total gross moon income per months:

![moons](https://i.imgur.com/JBDPTtB.png)

> [!NOTE]
> All ore compositions and ISK values shown on these screenshots are fake.

## Alliance Auth 6 integration

This branch is for integration testing. Pin the desired Alliance Auth version
explicitly, including the prerelease number for `allianceauth==6.0.0a2`.
AA 5.6.0, 5.7.1 and 6.0.0a2 all declare support for Python 3.12–3.14.
Moon Mining uses Django EveUniverse for ore, moon and reprocessing data.
No separate SDE import is required.

**Existing sites with owners must apply Moon Mining migration 0013 before
AA changes corporation primary keys.** Back up the database and pause writes
and workers. Install this build on AA 5 and run

```bash
python manage.py migrate moonmining 0013
```

Then proceed with the AA 6 upgrade and run `python manage.py migrate`.
If AA 6 is already installed but its key migration has not run, use the same
two commands in that order. Fresh installations can use the normal migration
command. Migration 0013 keeps existing owner IDs for refineries, notifications
and queued tasks, and gives the corporation link its own column. It is
forward-only. Restore the backup to roll back.

To run the AA 6 tests with Redis available, use `tox -e py314-django61`.
Only the tests use the factories from `allianceauth-app-utils`. Its current
release declares `allianceauth<6`, so this tox environment installs those
fixtures separately.

## Installation

### Step 1 - Check prerequisites

1. Moon Mining is a plugin for Alliance Auth.
If you don't have Alliance Auth running already, please install it first before proceeding.
(see the official [AA installation guide](https://allianceauth.readthedocs.io/en/latest/installation/auth/allianceauth/) for details)

2. Moon Mining needs the app [django-eveuniverse](https://github.com/AllianceAuth-Apps/django-eveuniverse) to function.
Please make sure it is installed, before before continuing.

### Step 2 - Install app

Make sure you are in the virtual environment (venv) of your Alliance Auth installation. Then install the newest release from PyPI:

```bash
pip install aa-moonmining
```

### Step 3 - Configure Auth settings

Configure your Auth settings (`local.py`) as follows:

- Add `'moonmining'` to `INSTALLED_APPS`
- Add below lines to your settings file:

```python
CELERYBEAT_SCHEDULE['moonmining_run_regular_updates'] = {
    'task': 'moonmining.tasks.run_regular_updates',
    'schedule': crontab(minute='*/10'),
}
CELERYBEAT_SCHEDULE['moonmining_run_report_updates'] = {
    'task': 'moonmining.tasks.run_report_updates',
    'schedule': crontab(minute=30, hour='*/1'),
}
CELERYBEAT_SCHEDULE['moonmining_run_value_updates'] = {
 'task': 'moonmining.tasks.run_calculated_properties_update',
 'schedule': crontab(minute=30, hour=3)
}
```

> [!TIP]
> The value updates are supposed to run once a day during off hours.
> Feel free to adjust the timing according to your timezone.

Can you add additional settings if you want to change any defaults.
See [Settings](#settings) for the full list.

### Step 4 - Finalize App installation

Run migrations & copy static files

```bash
python manage.py migrate
python manage.py collectstatic --noinput
```

Restart your supervisor services for Auth.

### Step 5 - Load ores from ESI

Please run the following management command to load all ores from ESI. This has to be done once only.

```bash
python manage.py moonmining_load_eve
```

Please wait until the loading is complete before continuing.

> [!NOTE]
> You can monitor the progress on by looking at how many tasks are running on the dashboard.

### Step 6 - Load prices from ESI

In order to get the current prices from ESI initially, please run the following command (assuming the name of your Auth installation is `myauth`):

```bash
python manage.py moonmining_calculate_all
```

Please wait until the loading is complete before continuing.

> [!TIP]
> You can monitor the loading progress on the dashboard.
> As long as the Task Queue shows more than 0 tasks the process is most likely still ongoing.

### Step 7 - Update EVE Online API Application

Update the Eve Online API app used for authentication in your AA installation to include the following scopes:

- `esi-industry.read_corporation_mining.v1`
- `esi-universe.read_structures.v1`
- `esi-characters.read_notifications.v1`
- `esi-corporations.read_structures.v1`

### Step 8 - Setup permissions

Finally you want to setup permission to define which users / groups will have access to which parts of the app.
Check out [permissions](#permissions) for details.

Congratulations! You are now ready to use Moon Mining!

## Member mining dashboard

Install this fork in place of `aa-moonmining` in the Auth environment. The
dashboard uses the extraction data and ESI sync already configured in Auth.
From a checkout, run `pip install .`, `python manage.py migrate`, and
`python manage.py collectstatic --noinput`. Restart Gunicorn and the Celery
workers and scheduler.

1. In Django admin under **Moon Mining → Refinery audiences**, create one rule per
   refinery name marker. For example, use `Public` with the group left blank,
   `Private` with the admin group, and `Nationalised` with the Nationalised group.
   Enter the literal marker as it appears in the structure name, including any
   separators that distinguish it from ordinary text. Matching ignores case.
   A refinery must belong to an enabled owner and match exactly one named rule
   for that rule to apply. For an admin catch-all, enter `*` in **Name contains**
   and select the admin group. A catch-all grants that group access to every
   enabled owner's refineries within the rule's dashboard time window, including
   unclassified refineries. Discord alerts continue to use named rules.
2. Set **Future hours** and **Past hours** on each rule. These default to 168
   and 72. Members in multiple groups can see the matching refineries for each
   group, with each rule's own time window. The dashboard reads current access
   and stored extraction data on every request and loads up to 25 rows at a time.
3. Grant `moonmining.view_member_dashboard` to the Member state or to the groups
   that should open the dashboard. This permission works on its own. Grant the
   legacy `moonmining.basic_access` and other operational permissions only to
   people who need the corresponding views. Those views apply the same refinery
   visibility rules and use their existing reporting periods. Moons without a
   refinery remain available under the existing survey permissions.

Legacy refinery views enforce the saved rules by default. Configure audiences in
Django admin after migration so operators can see their refineries again. Sites
that temporarily need the previous legacy visibility during migration can set
`MOONMINING_ENFORCE_REFINERY_AUDIENCES = False` in `local.py`. The member dashboard
enforces audience rules for members with standard access. Alerts use the saved
named audience rules.

Grant `moonmining.view_all_extractions` alongside the normal view permissions
to administrators who need access to all stored extractions, including those
belonging to disabled owners or unclassified refineries. In the Mining Dashboard,
**All refineries** and **Max** give this group the full date range. Administrators
can also select a configured audience to apply its rule and time window.

**Upcoming** shows scheduled chunk arrivals. **Awaiting fracture** shows arrived
chunks with a future auto-fracture time. **Recently fractured** uses a recorded
fracture timestamp. A belt can be mined out before it disappears from the view.
The ore bar shows each recorded ore's share of the total extraction volume and
uses the same rarity colors as the moon list. When recorded volumes are missing,
it shows an estimate based on the saved moon composition.

Use the filters above the tabs to choose an audience you can access, a timeframe,
or ores. **All audiences** and **Max** use your assigned audiences and their
configured time windows. **24h** and **48h** count forward from now for upcoming
arrivals and backward from now for arrived or fractured chunks. Select any
combination of rarity groups and individual ores to find extractions containing
at least one of them.

### Discord alerts

In **Django admin → Moon Mining → Refinery audiences**, edit an audience and paste
its **Discord webhook URL** under **Discord alerts**. Select any combination of
chunk arrival, manual fracture, and automatic fracture. Give the destination
channel the same read permissions as its Auth audience. The URL is stored in
the Auth database. To change it, paste a replacement. To stop sending, tick
**Remove webhook** and save.

To ping roles in the destination server, paste their numeric IDs into **Discord
role IDs**. Separate IDs with commas, spaces, or newlines. Each enabled event for
the audience mentions those roles above the embed. Leave the field blank for
alerts without pings. The roles must be mentionable in Discord.

Existing webhook keys continue to use `MOONMINING_DISCORD_WEBHOOKS` until you
replace or remove them in admin. Once every audience has moved, remove the legacy
mapping from `local.py`.

For scheduled delivery, add this Celery Beat entry to `local.py`.

```python
CELERYBEAT_SCHEDULE['moonmining_send_discord_alerts'] = {
    'task': 'moonmining.tasks.send_discord_alerts',
    'schedule': 60.0,
}
```

Celery reads Moon Mining's stored ESI notifications. The regular ESI sync still
determines when new events arrive. The alert task considers events from the last
hour and requires a configured destination. If Structures also sends these events to
the same channels, remove those routes there to avoid duplicate posts. Check
**Discord alert deliveries** in Django admin for delivery status. Discord rate
limits trigger up to two retries within the event window. An unconfirmed send
requires checking Discord before replaying it.

## User Manual

### Pricing

The app uses average market prices as basis for all price calculations.
Average market prices are same prices that you also see in the Eve client e.g. for the mining ledger or fitting costs.
These can be slightly different from Jita prices, since they are represent an average across all of New Eden, not just Jita / The Forge.

The calculation of ore prices can be done in two different ways.

### Default ore pricing

The default ore pricing uses the average market prices directly to calculate ore prices.
This is the same approach that the Eve client uses in the mining ledger or when scheduling an extraction.
So the main benefit of this approach that you will see the same prices in-game and in the app.

### Reprocess ore pricing

The disadvantage of this approach is that average market prices for ores are not always accurate.
Ores are rarely sold directly on the market, instead most people of refining their ores and selling the refined materials instead. This is because they have they are much smaller in volume making them easier to transport. The total value of the refined materials is also often higher then the value of the ore.

Therefore you can also chose to use refined ore pricing.
This will give you more accurate prices, but the values will be very different from what you may be used to see in the Eve client. For this approach the app calculates the price for a unit of ore as the sum total of it's refined materials. For the materials again the average market price is used.

Please see the settings `MOONMINING_USE_REPROCESS_PRICING` and `MOONMINING_REPROCESSING_YIELD` for configuring the ore pricing approach.

After you changed the settings for price calculation, you please restart your AA services so that the changes to your settings become effective. Next please run the following command to recalculate all prices:

```bash
python manage.py moonmining_calculate_all
```

> [!NOTE]
> You can see the current prices used for all ores in the app in the ore prices report.

### Labels

To help with organizing your moons you can label them. For example you might have some of your moons rented out to a third party.
Just add a label "Rented out to X" to those moons and the moons and related extractions will show that label allowing you to quickly recognize which are related to your renters.

Labels are created on the admin site under Label and can then be assigned under Moon.

## Permissions

Here is an overview of all permissions:

Name | Description
-- | --
`moonmining.basic_access` | Can access the operational Moon Mining views, subject to their additional permissions.
`moonmining.view_member_dashboard` | Can open the member dashboard and read the extractions within the user's refinery audiences.
`moonmining.upload_moon_scan` | This permission allows users to upload moon scan data.
`moonmining.extractions_access` | User can access extractions and view owned moons.
`moonmining.view_all_extractions` | Grants unrestricted refinery visibility in the permitted extraction and owned moon views, including the member dashboard.
`moonmining.reports_access` | User can access reports.
`moonmining.view_all_moons` | User can view all moons in the database and see own moons.
`moonmining.add_refinery_owner` | This permission is allows users to add their tokens to be pulled from when checking for new extraction events.
`moonmining.view_moon_ledgers` | Users with this permission can view the mining ledgers from past extractions from moons they have access to.

## Settings

Here is a list of available settings for this app. They can be configured by adding them to your AA settings file (`local.py`).

Note that all settings are optional and the app will use the documented default settings if they are not used.

Name | Description | Default
-- | -- | --
`MOONMINING_ADMIN_NOTIFICATIONS_ENABLED` | whether admins will get notifications about important events like when someone adds a structure owner | `True`
`MOONMINING_COMPLETED_EXTRACTIONS_HOURS_UNTIL_STALE` | Number of hours an extractions that has passed its ready time is still shown on the upcoming extractions tab. | `12`
`MOONMINING_REPROCESSING_YIELD` | Reprocessing yield used for calculating all values | `0.85`
`MOONMINING_USE_REPROCESS_PRICING` | Whether to calculate prices from it's reprocessed materials or not. Will use direct ore prices when switched off | `False`
`MOONMINING_VOLUME_PER_DAY` | Maximum ore volume per day used for calculating moon values. | `960400`
`MOONMINING_DAYS_PER_MONTH` | Average days per months used for calculating moon values. | `30.4`
`MOONMINING_OVERWRITE_SURVEYS_WITH_ESTIMATES` | Whether uploaded survey are automatically overwritten by product estimates from extractions to keep the moon values current | `False`

## Management Commands

The following management commands are available to perform administrative tasks:

Name | Description
-- | --
`moonmining_calculate_all` | Calculate all properties for moons and extractions.
`moonmining_export_moons` | Export all moons to a file in CSV format. Note: The file can be imported with the import command.
`moonmining_import_moons` | Import moons from a CSV file.
`moonmining_load_eve` | Pre-loads data required for this app from ESI to improve app performance.
`moonstuff_export_moons` | Export all moons from aa-moonstuff v1 to a CSV file, which can later be used to import the moons into the Moon Mining app with the `moonmining_import_moons` command.

> [!TIP]
> Run any command with `-h` to see all options.

### CSV Format

Example of the CSV format used by  `moonmining_export_moons`, `moonmining_import_moons` and `moonstuff_export_moons`:

```plain
moon_id,ore_type_id,amount
40002768,45512,0.191399
40002768,46685,0.0928981
40002768,46678,0.463296
40002768,46679,0.252407
40002788,46681,0.170678
40002788,46687,0.335634
40002788,46683,0.40017
40002788,45511,0.0935172
```

## FAQ

### Extractions

- Q: Why does the tool not show values and ores for all my extractions?
- A: Unfortunately, the Eve Online API does only provide basic information for extractions.
Additional information like the list of ores are retrieved by trying to match moon mining notifications to extractions.
However, that process it not 100% reliable. For example the API returns the latest notifications only,
so notifications for extractions that have been setup weeks ago might no longer be available.

### Prices

- Q: How are the prices and values of ores calculated?
- A: All ore prices are **average prices** (not Jita prices),
which are the current average price of an item accross all of New Eden and the same that the in-game client is showing,
e.g. for price estimates when scheduling an extraction.

## History

This project started as a fork from [aa-moonstuff](https://gitlab.com/colcrunch/aa-moonstuff) in 2019,
but as diverged heavily since then through two major iterations.
The first iteration was called Moon Planner and used internally.
It had a very different data model build upon [allianceauth-evesde](https://gitlab.com/ErikKalkoken/allianceauth-evesde).
The current version is the second iteration and is build upon [django-eveuniverse](https://github.com/AllianceAuth-Apps/django-eveuniverse).
We like to take the opportunity to thank @colcrunch for providing a great starting point with moonstuff.
