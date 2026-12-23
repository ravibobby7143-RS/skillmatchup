# A watchlist from start to finish

Add topics. `--allow-network` is your one-time yes to sending the topic words to skills.sh and GitHub:

```bash
skillmatchup watch add trading --allow-network
```

```bash
skillmatchup watch add "kubernetes helm"
```

Look once now, without waiting for the schedule:

```bash
skillmatchup digest
```

Let it look every Monday at nine, and stay quiet at night:

```bash
skillmatchup schedule --install --weekly --day mon --at 09:00 --online
```

```bash
skillmatchup config set notify.quiet_hours 22:00-08:00
```

Pause a topic for two weeks, silence it, or drop it:

```bash
skillmatchup watch snooze trading --days 14
```

```bash
skillmatchup watch mute trading
```

```bash
skillmatchup watch remove trading
```

What a report looks like: [digest-report.txt](digest-report.txt).
