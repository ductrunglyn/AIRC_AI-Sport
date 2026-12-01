# App Screens and API Calls

Screen inventory based on the iOS, Android, and shared source code.
Includes screens, tabs, modals, and user actions.
Action requests run when the corresponding action is triggered.
Endpoint paths are relative to the configured API base URL.

## Screens

| Screen / flow | API calls |
|---|---|
| Home / Discovery | `GET V2/discovery` |
| Follow/unfollow from Discovery | `POST usersFavourites/post`, `DELETE usersFavourites/delete` |
| Arena | `GET V2/arena/{id}` |
| Feed / Reels | Signed out: `GET V2/feed/publicList`; signed in: `GET V2/feed/list` |
| Entry details / Challenge | `GET items/get` |
| Feed and Challenge actions | Like: `POST items/like`; react: `POST reactions/post`; save: `POST itemsSaved/post`; unsave: `DELETE itemsSaved/delete` |
| Delete entry — iOS | `DELETE items/delete` |
| Challenge page / participants | `GET items/get`, `GET items/feedParent`; private access code: `GET V2/privateAccess/challenge` |
| Challenge instructions — iOS | `GET items/get`, `GET user/get` |
| Challenge details — Android | Reuses `ChallengePageScreenViewModel`, which loads the challenge page data |
| Challenge ranking | `GET V2/ranking/challenge` |
| Challenge search / suggestions | `GET items/getTitles` |
| User search | `GET user/getNicknames` |
| Search results / categories | `GET items/feedSearch`, filtered by `title`, `idReaction`, or `mostliked` |
| Saved challenges | `GET itemsSaved/get` |
| My profile | `GET user/get`, `GET items/feedUser` |
| Other user's profile | `GET user/get`, `GET items/feedUser` |
| Other user's profile actions | Favorite: `POST usersFavourites/post`, `DELETE usersFavourites/delete`; block: `POST usersBlocked/post` |
| User challenges / active / won | `GET items/feedUser`, with `type`: all `1`, won `2`, active `3` |
| Favorite users | `GET usersFavourites/get` |
| Blocked users | `GET usersBlocked/get`; unblock: `DELETE usersBlocked/delete` |
| Edit profile / personal details | Load: `GET user/get`; save: `POST user/put`; photo change: AWS upload |
| Delete account — iOS | `DELETE user/delete` |
| Sign in | `POST user/login` |
| Sign up | `POST user/post` |
| Recover password | `POST user/recoverpass` |
| Report entry | `GET itemsRepor/getReportTypes`, `POST itemsRepor/post` |
| Create challenge: select photo/video | No API call of its own |
| Create challenge: form and description | On publish: AWS upload and `POST V2/publisher/createChallenge` |
| Join a challenge | On publish: AWS upload and `POST items/join` |
| Enter private challenge code | `POST V2/privateAccess/validateChallenge` |
| Reaction picker | iOS uses local/configuration data; Android defines `GET reactions/get` in its repository |
| Share — iOS | Share link: no API call; Instagram Stories: `GET items/get` and image download |
| Settings / terms / privacy | No API call of its own; legal documents open as web pages |
| Tutorial / Onboarding | No API call of its own |
| Camera / gallery / media preview | No API call of its own |
| Publishing confirmation / Feedback | No API call of its own |
| Minimum version / errors / permissions | No API call of its own; minimum version depends on startup configuration |
| Environment selector — iOS | No API call of its own |

## Startup Configuration

`GET config/get` supplies configuration used by multiple screens.

## Source References

- [Shared endpoints](shared/Sources/AgonupCore/Endpoints)
- [iOS DataSources](ios/Agonup/DataSources)
- [Android APIService](android/app/src/main/java/com/agonup/core/data/remote/APIService.kt)
