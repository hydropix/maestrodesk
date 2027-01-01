- Daily check of the logins: a Claude login that expires soon is a notification on the phone, at most one per day and per
  login, no longer a failure alert. An expired or broken login still fails the check, and so does a reminder that reached
  no device. **Upgrading**: deploy `dispatch`; nothing to restart. See [docs/worker-token.md](docs/worker-token.md).
