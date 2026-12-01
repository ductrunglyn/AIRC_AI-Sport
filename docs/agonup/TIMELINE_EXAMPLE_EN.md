# Timeline: API calls and example iOS code

## 1. Which call gives the timeline

| Call | Returns |
|---|---|
| `GET /V2/feed/list?page=0&pageSize=10` (same as `items/feed`) | The timeline (Feed / Reels): challenges and the videos posted to them, ranked like the old app (score, then finish date) |
| `GET /V2/feed/publicList?page=0&pageSize=10` | The timeline before sign-in (finish date, then score) |
| `GET /items/feedParent?idParent=<challenge id>&page=0&pageSize=10` | The videos posted to one challenge |

In the timeline, an entry is a video posted to a challenge when its `item.idItemChallange` is set, and a challenge when it is null.

**Request rules:**
- Send `Authorization: Bearer <token>` (from `POST /user/login`).
- `page` starts at 0, and `pageSize` is at most 20.
- The response is `{"lastPage": bool, "items": [{"item": {...}, ...}]}`.

**What to use in each `item`:**

| Field | Use | Until it is ready (null), use |
|---|---|---|
| `posterUrl` | Image shown at once in the cell | `imageUrlAws` |
| `previewUrl` | Muted autoplay in the timeline | `videoUrlAws` |
| `hlsUrl` | Full-screen playback | `videoUrlAws` |

On the test server, only the challenge `1000000` ("Best basketball trick shot") has real videos: 19 of its 21 entries have the three links. The other 2 entries, and the other test challenges, were created without a video file, so their links are null.

## 2. Try it with curl

```bash
API=https://apipre.agonup.com
TOKEN=$(curl -s -X POST "$API/user/login" -H 'Content-Type: application/json' \
  -d '{"email":"alice@api.test","pass":"<password>"}' | jq -r .token)

# The timeline (challenges and posted videos)
curl -s "$API/V2/feed/list?page=0&pageSize=10" -H "Authorization: Bearer $TOKEN" \
  | jq '[.items[].item | {id, idItemChallange, nickname, posterUrl, previewUrl, hlsUrl}]'

# Videos of one challenge
curl -s "$API/items/feedParent?idParent=1000000&page=0&pageSize=10" -H "Authorization: Bearer $TOKEN" \
  | jq '{lastPage, videos: [.items[].item | {id, nickname, posterUrl, previewUrl, hlsUrl}]}'
```

## 3. Example iOS app (SwiftUI, iOS 16+)

A complete single-file example. It does what the streaming proposal describes:
- shows the poster at once;
- autoplays the muted preview with a small pool of reused players;
- preloads the next 2 videos;
- stops off-screen players;
- loads more pages near the end of the list;
- plays HLS in full screen on tap.

**To run it:**
1. Create a new SwiftUI app in Xcode.
2. Replace its code with this file.
3. Set the password.
4. The example is written for the Swift 5 language mode. If your project uses Swift 6, set Build Settings → Swift Language Version → Swift 5.

For production, cache the posters with an image library (Nuke, Kingfisher or SDWebImage).

We checked the API calls against the test server, and the Swift syntax with the Swift 6.0 compiler. We have not run the app on an iPhone ourselves.

```swift
import SwiftUI
import AVKit

// MARK: - API

struct FeedResponse: Decodable {
    let lastPage: Bool
    let items: [FeedEntry]
}

struct FeedEntry: Decodable {
    let item: FeedItem
}

struct FeedItem: Decodable, Identifiable {
    let id: Int
    let title: String?
    let nickname: String?
    let posterUrl: URL?
    let previewUrl: URL?
    let hlsUrl: URL?
    let imageUrlAws: URL?   // older fields: used until the streaming copies are ready
    let videoUrlAws: URL?

    var poster: URL? { posterUrl ?? imageUrlAws }
    var preview: URL? { previewUrl ?? videoUrlAws }
    var fullScreen: URL? { hlsUrl ?? videoUrlAws }
}

final class AgonUpAPI {
    let base = URL(string: "https://apipre.agonup.com")!
    private(set) var token: String?

    func login(email: String, password: String) async throws {
        var request = URLRequest(url: base.appending(path: "user/login"))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(["email": email, "pass": password])
        let (data, _) = try await URLSession.shared.data(for: request)
        struct Login: Decodable { let token: String? }
        token = try JSONDecoder().decode(Login.self, from: data).token
    }

    /// One page of the videos of a challenge. For the whole timeline call "V2/feed/list" (same response shape).
    func challengeVideos(challengeId: Int, page: Int, pageSize: Int = 10) async throws -> FeedResponse {
        var url = base.appending(path: "items/feedParent")
        url.append(queryItems: [
            URLQueryItem(name: "idParent", value: String(challengeId)),
            URLQueryItem(name: "page", value: String(page)),
            URLQueryItem(name: "pageSize", value: String(pageSize)),
        ])
        var request = URLRequest(url: url)
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let (data, _) = try await URLSession.shared.data(for: request)
        return try JSONDecoder().decode(FeedResponse.self, from: data)
    }
}

// MARK: - Player pool: a few players reused by the cells, never one per cell

final class PlayerPool {
    private let players: [AVPlayer]
    private var next = 0
    private var inUse: [Int: AVPlayer] = [:]                 // item id -> player
    private var loopObservers: [Int: NSObjectProtocol] = [:]
    private var preloaded: [URL: AVURLAsset] = [:]

    init(size: Int = 4) {
        players = (0..<size).map { _ in
            let player = AVPlayer()
            player.isMuted = true
            player.automaticallyWaitsToMinimizeStalling = false   // start as soon as there is data
            return player
        }
    }

    /// Creates the asset early and loads it, so the video starts at once when its cell appears.
    func preload(_ url: URL) {
        guard preloaded[url] == nil else { return }
        let asset = AVURLAsset(url: url)
        preloaded[url] = asset
        Task { _ = try? await asset.load(.isPlayable) }
        if preloaded.count > 8, let oldest = preloaded.keys.first { preloaded.removeValue(forKey: oldest) }
    }

    func play(_ item: FeedItem) -> AVPlayer? {
        guard let url = item.preview else { return nil }
        if let player = inUse[item.id] { return player }

        let player = players[next]
        next = (next + 1) % players.count
        if let previous = inUse.first(where: { $0.value === player }) { stop(previous.key) }

        let playerItem = AVPlayerItem(asset: preloaded[url] ?? AVURLAsset(url: url))
        playerItem.preferredForwardBufferDuration = 2         // small buffer: faster start in the timeline
        player.replaceCurrentItem(with: playerItem)
        loopObservers[item.id] = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemDidPlayToEndTime, object: playerItem, queue: .main
        ) { [weak player] _ in
            player?.seek(to: .zero)
            player?.play()
        }
        inUse[item.id] = player
        player.play()
        return player
    }

    func stop(_ itemId: Int) {
        guard let player = inUse.removeValue(forKey: itemId) else { return }
        player.pause()
        player.replaceCurrentItem(with: nil)                 // stop downloading once the cell is off screen
        if let observer = loopObservers.removeValue(forKey: itemId) {
            NotificationCenter.default.removeObserver(observer)
        }
    }
}

// MARK: - Views

/// An AVPlayer without controls, for the timeline.
struct PlayerLayerView: UIViewRepresentable {
    let player: AVPlayer

    final class PlayerUIView: UIView {
        override class var layerClass: AnyClass { AVPlayerLayer.self }
        var playerLayer: AVPlayerLayer { layer as! AVPlayerLayer }
    }

    func makeUIView(context: Context) -> PlayerUIView {
        let view = PlayerUIView()
        view.playerLayer.videoGravity = .resizeAspectFill
        return view
    }

    func updateUIView(_ view: PlayerUIView, context: Context) {
        view.playerLayer.player = player
    }
}

struct VideoCell: View {
    let item: FeedItem
    let pool: PlayerPool
    @State private var player: AVPlayer?
    @State private var showFullScreen = false

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            AsyncImage(url: item.poster) { image in              // the poster shows at once
                image.resizable().scaledToFill()
            } placeholder: {
                Color.black
            }
            if let player {
                PlayerLayerView(player: player)                   // the preview plays on top of it
            }
            Text(item.nickname ?? "")
                .font(.headline)
                .foregroundStyle(.white)
                .padding()
        }
        .frame(height: 560)
        .clipped()
        .contentShape(Rectangle())
        .onAppear { player = pool.play(item) }
        .onDisappear { pool.stop(item.id); player = nil }
        .onTapGesture {
            pool.stop(item.id)
            player = nil
            showFullScreen = true
        }
        .fullScreenCover(isPresented: $showFullScreen, onDismiss: { player = pool.play(item) }) {
            FullScreenPlayer(url: item.fullScreen)
        }
    }
}

/// Full screen: HLS, no bitrate cap, so it moves up to 720p or 1080p when the network allows.
struct FullScreenPlayer: View {
    let url: URL?
    @Environment(\.dismiss) private var dismiss
    @State private var player = AVPlayer()

    var body: some View {
        VideoPlayer(player: player)
            .ignoresSafeArea()
            .overlay(alignment: .topTrailing) {
                Button("Close") { dismiss() }
                    .padding()
            }
            .onAppear {
                guard let url else { return }
                player.replaceCurrentItem(with: AVPlayerItem(url: url))
                player.play()
            }
            .onDisappear { player.pause() }
    }
}

struct TimelineView: View {
    let api: AgonUpAPI
    let challengeId: Int
    @State private var items: [FeedItem] = []
    @State private var page = 0
    @State private var lastPage = false
    @State private var loading = false
    @State private var pool = PlayerPool()

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 2) {
                ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                    VideoCell(item: item, pool: pool)
                        .onAppear {
                            preloadNext(after: index)
                            if index >= items.count - 3 { Task { await loadMore() } }
                        }
                }
            }
        }
        .background(Color.black)
        .task { await loadMore() }
    }

    private func loadMore() async {
        guard !loading, !lastPage else { return }
        loading = true
        defer { loading = false }
        do {
            let response = try await api.challengeVideos(challengeId: challengeId, page: page)
            let known = Set(items.map(\.id))
            items += response.items.map(\.item).filter { !known.contains($0.id) }
            lastPage = response.lastPage
            page += 1
        } catch {
            print("Timeline error:", error)
        }
    }

    /// Preload the next 2 videos while the current one plays.
    private func preloadNext(after index: Int) {
        for next in items.dropFirst(index + 1).prefix(2) {
            if let url = next.preview { pool.preload(url) }
        }
    }
}

@main
struct TimelineDemoApp: App {
    private let api = AgonUpAPI()
    @State private var ready = false

    var body: some Scene {
        WindowGroup {
            Group {
                if ready {
                    TimelineView(api: api, challengeId: 1000000)
                } else {
                    ProgressView()
                }
            }
            .task {
                do {
                    try await api.login(email: "alice@api.test", password: "<password>")
                } catch {
                    print("Login error:", error)
                }
                ready = true
            }
        }
    }
}
```
