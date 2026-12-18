// Synced from Settings.ini (and auto-updated by TikTokConnect.lua when mappings change).
window.TIKTOK_GIFT_MENU = {
  "title": "TikTok Gift Rewards",
  "subtitle": "Send a gift, then type the command in chat!",
  "timeoutSeconds": 90,
  "imageBase": "../TTGifts/gifts/",
  "timing": {
    "showSeconds": 15.0,
    "waitSeconds": 45.0,
    "staggerMs": 140
  },
  "updatedAt": "2026-12-18T12:35:43Z",
  "items": [
    {
      "gift": "Money Gun",
      "rewardKey": "CR_ChangeFavorite",
      "title": "Change Favorite Pokémon",
      "tag": "Random Slot",
      "description": "Swap one of the favorite Pokémon on the tracker",
      "command": "!fav <Pokemon>",
      "accent": "pink"
    },
    {
      "gift": "Game Controller",
      "rewardKey": "CR_PickBallOnce",
      "title": "Pick Starter Ball",
      "tag": "1 Run",
      "description": "Choose my starter ball for the next run",
      "command": "!ball left | mid | right",
      "accent": "cyan"
    },
    {
      "gift": "Boxing Gloves",
      "rewardKey": "CR_PickBallUntilOut",
      "title": "Pick Starter Ball (Until Out)",
      "tag": "Until Lab Exit",
      "description": "Control the starter ball until we make it out of the lab!",
      "command": "!ball left | mid | right",
      "accent": "gold"
    }
  ]
};
