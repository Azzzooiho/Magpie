# Data sources: what we checked

Checked 2026-12-24 against live docs and live calls (test country: FR).
"Works" means a real call returned the expected data. Steam calls marked "Yes" were tested with a
real key sent in a header; ITAD calls have not been tested with a key.

## IsThereAnyDeal (ITAD), API 2.11.0

Docs: https://docs.isthereanydeal.com/

**Blocker: registration of new apps is paused.** The docs expect it to reopen in Q1 2027,
possibly with a changed API and terms. Existing keys keep working.

| Need | Endpoint | Key? | Result |
|---|---|---|---|
| Steam app ID to ITAD ID | `POST /lookup/id/shop/61/v1` | No | Works |
| List of stores | `GET /service/shops/v1` | No | Works, 36 stores for FR |
| Prices, lows (all time, 1 year, 3 months), expiry, voucher, DRM | `POST /games/prices/v3`, up to 200 games | Yes | 403 without key |
| Low with date and store | `POST /games/historylow/v1` | Yes | Not tested |
| Price history (3 months unless `since` is set) | `GET /games/history/v2`, one game per call | Yes | Not tested |
| Giveaways | `GET /giveaways/v1` | Yes | 403 without key |

- Limit: 1,000 requests per 5 minutes with a verified email; lower limits announced for
  unverified accounts. A 429 carries `Retry-After`. Working around limits means a ban.
- The key can go in the `ITAD-API-Key` header, which keeps it out of URLs.
- Terms: personal use allowed. We must not alter prices or strip affiliate tags from links,
  imply affiliation, or compete with ITAD. We should credit and link to ITAD.
- ITAD's own waitlist webhooks need no API app, but ITAD must be able to reach the receiver
  from the internet, so they do not suit a LAN-only server.

## Steam Web API (official)

Docs: https://partner.steamgames.com/doc/webapi_overview

| Need | Endpoint | Key? | Result |
|---|---|---|---|
| Library and playtime | `IPlayerService/GetOwnedGames` | Yes | Key accepted; test account came back empty, so real data is still unproven |
| Recently played | `IPlayerService/GetRecentlyPlayedGames` | Yes | Key accepted; same empty result |
| Profile visibility | `ISteamUser/GetPlayerSummaries` | Yes | Works |
| Custom profile name to Steam ID | `ISteamUser/ResolveVanityURL` | Yes | Works |
| Wishlist | `IWishlistService/GetWishlist` | Yes | Works. **Without a key it silently answers with an empty list** |
| Reviews | `IUserReviewsService/GetAppReviews` | No | Works |
| All store apps | `IStoreService/GetAppList` | Yes | Works |

- The key can go in the `x-webapi-key` header.
- Seen live: an account whose profile is public (`communityvisibilitystate` 3) still returned an
  empty library with HTTP 200. A public profile does not prove that game details are readable.
- The library is returned only if game details are visible to us. An empty reply is therefore
  "unknown", never "owns nothing". The wishlist gives `{"response":{}}` when it has nothing to
  show, and that alone does not say whether it is private or really empty.
- `IWishlistService` is in Steam's live API list; we found no Valve documentation page for it.
- Terms limit use to 100,000 calls a day (from a web search summary; the terms page itself
  was not reachable from the development environment).
- The old `store.steampowered.com/appreviews/` endpoint is deprecated and now redirects to the
  store home page. Do not use it.

## Steam store data (unofficial)

No official docs or stated limits. Isolate, cache heavily, expect breakage.

| Need | Endpoint | Key? | Result |
|---|---|---|---|
| Weighted tags, reviews, release, Deck/Linux support, player modes, controller | `IStoreBrowseService/GetItems` (batched) | No | Works |
| Steam price, regular price, discount end date | same call, `include_all_purchase_options` | No | Works |
| Find candidate games by tag | `IStoreQueryService/Query` | No | Works |
| Tag names | `IStoreService/GetTagList` | No | Works |
| Genres, type, DLC list, adult content flags | `store.steampowered.com/api/appdetails` | No | Works |
| Search by title | `store.steampowered.com/api/storesearch` | No | Works; soundtracks are mixed in as `app` |

- Community reports put `appdetails` at about 200 requests per 5 minutes. Unconfirmed.
- Steam gives its own current price and a "lowest recent price", not an all-time low.

## Alerts

Discord and ntfy were not reachable from the development environment and have not been tested.
