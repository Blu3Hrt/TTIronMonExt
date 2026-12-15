# Mapping examples — illustrations only

Nothing in this file is an approved price list, and none of it is loaded by the
bridge. The shipped config has an **empty** `giftMap` on purpose.

## Shape

```json
"giftMap": [
  { "giftId": "5655", "giftName": "Rose", "rewardKey": "CR_PickBallOnce", "identityVerified": true },
  { "giftId": "9999", "giftName": "Some Bigger Gift", "rewardKey": "CR_PickBallUntilOut", "identityVerified": true }
]
```

`giftId` is the authoritative key; `giftName` is a readable label. An entry without
a `giftId` is a name-only import and is treated as **unverified identity**, so it
needs confirming against a captured gift payload before it is trusted.

## Ambiguity is a failure, not a tie-break

If the same gift is bound to two different rewards, that gift resolves to nothing
until a human fixes it. Not first-wins, not last-wins. Binding the same gift to the
same reward twice is harmless.

## Unknown gifts

An unmapped gift does not enter the redemption workflow at all: no prompt, no
ticket, no implied obligation. A viewer who sent something unrecognised was never
promised anything, so the bridge says nothing about it in chat.

## Legacy import

The old extension's string still parses:

```
Rose:CR_PickBallOnce,Heart:CR_ChangeFavorite
```

Every entry from that form lands as unverified, because it identifies the gift by
display name and display names are not stable.

## Coin values

Gift coin value is recorded as audit information only. It never selects a reward:
a threshold would silently turn unrelated gifts into starter picks, and a
higher-value gift must not quietly upgrade itself to "until out".
