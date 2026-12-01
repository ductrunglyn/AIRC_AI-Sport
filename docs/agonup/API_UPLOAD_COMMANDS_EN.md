# API calls used to upload the videos

These are the same calls the mobile app makes. Each video goes through 4 steps.

```bash
API=https://apipre.agonup.com
EMAIL=load20@api.test          # a test user who has not joined the challenge yet
PASS='<password>'              # sent separately
VIDEO=video.mp4
CHALLENGE=1000000              # "Best basketball trick shot"

# 1. Sign in
TOKEN=$(curl -s -X POST "$API/user/login" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"pass\":\"$PASS\"}" | jq -r .token)

# 2. Get an upload URL
UP=$(curl -s "$API/upload/url?kind=video" -H "Authorization: Bearer $TOKEN")
KEY=$(echo "$UP" | jq -r .key)
URL=$(echo "$UP" | jq -r .uploadUrl)

# 3. Upload the video
curl -s -X PUT "$URL" -H 'Content-Type: video/mp4' --data-binary @"$VIDEO"

# 4. Join the challenge
curl -s -X POST "$API/items/join" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"item\":{\"idItemChallange\":$CHALLENGE,\"videoUrl\":\"$KEY\"}}"
```

- A user can join a challenge only once, so use a different test user for each video.
- The AI results appear in the backoffice 2–5 minutes after the join, on the client's AI Intelligence page (`/o/1/ai`).
