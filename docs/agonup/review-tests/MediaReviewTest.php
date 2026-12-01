<?php

use App\Domain\Media\MediaProcessor;
use App\Domain\Media\MediaTools;
use App\Domain\Submissions\SubmissionResult;
use App\Enums\UploadState;
use App\Jobs\ProcessUploadedVideo;
use App\Models\Challenge;
use App\Models\MediaAsset;
use App\Models\Submission;
use App\Models\User;
use Illuminate\Support\Facades\Queue;
use Illuminate\Support\Facades\Storage;

require_once __DIR__.'/ReviewHelpers.php';

/*
 * Security review 2026-11-04: uploads and media (findings C1, C2, C3).
 * Each test PASSES while the problem exists. See ReviewHelpers.php.
 */

it('[C1] accepts a submission whose video was never uploaded, because MEDIA_PROCESSING is off by default', function () {
    Storage::fake('media');
    [, , $cycle, $challenge] = liveArenaChallenge(5);
    $user = User::factory()->create();
    $key = "{$user->id}/video/this-file-does-not-exist.mp4";

    expect(config('media.processing'))->toBeFalse()   // the default when MEDIA_PROCESSING is not set
        ->and(Storage::disk('media')->exists($key))->toBeFalse();

    $this->postJson('/items/join', ['item' => ['idItemChallange' => $challenge->id, 'videoUrl' => $key]], rvToken($user))
        ->assertOk()->assertJsonPath('success', true);

    expect(MediaAsset::where('storage_key', $key)->first()->upload_state)->toBe(UploadState::Usable)
        ->and(Submission::count())->toBe(1)
        ->and($cycle->fresh()->used_submissions)->toBe(1);   // the client's quota is charged for a missing file
});

it('[C2] rejects the app\'s first items/join when MEDIA_PROCESSING is on, because the video is only registered at join time', function () {
    config(['media.processing' => true]);
    Queue::fake();   // production runs jobs on an asynchronous queue: the worker has not run yet when join answers
    Storage::fake('media');
    [, , $cycle, $challenge] = liveArenaChallenge(5);
    $user = User::factory()->create();

    // The app's real sequence: ask for an upload URL, upload the file, then join.
    $key = $this->getJson('/upload/url', rvToken($user))->assertOk()->json('key');
    Storage::disk('media')->put($key, 'video-bytes');
    expect(MediaAsset::where('storage_key', $key)->exists())->toBeFalse();   // asking for the URL registered nothing

    $this->postJson('/items/join', ['item' => ['idItemChallange' => $challenge->id, 'videoUrl' => $key]], rvToken($user))
        ->assertStatus(400)->assertJsonPath('reason', SubmissionResult::VIDEO_NOT_USABLE);

    Queue::assertPushed(ProcessUploadedVideo::class);
    expect(MediaAsset::where('storage_key', $key)->first()->upload_state)->toBe(UploadState::Pending)
        ->and(Submission::count())->toBe(0)
        ->and($cycle->fresh()->used_submissions)->toBe(0);
});

it('[C2] publishes app challenges on the public feed while their video is pending or failed', function () {
    config(['media.processing' => true]);
    Queue::fake();
    $user = User::factory()->create();

    $posted = $this->postJson('/items/post', ['item' => ['title' => 'Pending video challenge', 'description' => 'x', 'videoUrl' => "{$user->id}/video/missing-1.mp4"], 'weeksActive' => 1], rvToken($user))
        ->assertOk()->json('item.id');
    $created = $this->postJson('/V2/publisher/createChallenge', ['item' => ['title' => 'Failed video challenge', 'description' => 'y', 'videoUrl' => "{$user->id}/video/missing-2.mp4"], 'finishDate' => now()->addWeek()->format('Y-m-d\TH:i:s')], rvToken($user))
        ->assertOk()->json('item.id');

    Challenge::find($created)->parentVideo->update(['upload_state' => UploadState::Failed]);

    expect(Challenge::find($posted)->parentVideo->upload_state)->toBe(UploadState::Pending)
        ->and(Challenge::publiclyListed()->whereKey([$posted, $created])->count())->toBe(2);

    $this->getJson('/V2/feed/publicList')->assertOk()
        ->assertJsonFragment(['title' => 'Pending video challenge'])
        ->assertJsonFragment(['title' => 'Failed video challenge']);
});

it('[C3] gives the app an S3 upload URL that limits neither size nor content type', function () {
    config(['filesystems.disks.media' => ['driver' => 's3', 'key' => 'AKIAREVIEWEXAMPLE0000', 'secret' => 'review-only-secret', 'region' => 'eu-west-1', 'bucket' => 'review-bucket', 'url' => null, 'endpoint' => null, 'use_path_style_endpoint' => false, 'throw' => true]]);
    Storage::forgetDisk('media');
    $user = User::factory()->create();

    $response = $this->getJson('/upload/url', rvToken($user))->assertOk();
    parse_str((string) parse_url($response->json('uploadUrl'), PHP_URL_QUERY), $query);
    $headers = array_map('strtolower', array_keys($response->json('headers') ?? []));

    expect($response->json('method'))->toBe('PUT')
        ->and($query['X-Amz-SignedHeaders'])->toBe('host')   // only the host is signed: any body, any type, any size
        ->and($headers)->not->toContain('content-type')
        ->and($headers)->not->toContain('content-length')
        ->and($response->json('expiresInSeconds'))->toBe(1800);
});

it('[C3] copies the whole uploaded file to the worker\'s disk before checking anything', function () {
    config(['media.processing' => true]);
    Queue::fake();
    Storage::fake('media');
    $seen = new ArrayObject;
    app()->instance(MediaTools::class, new class($seen) implements MediaTools
    {
        public function __construct(private ArrayObject $seen) {}

        public function probe(string $localPath): ?array
        {
            $this->seen['bytes'] = filesize($localPath);

            return null;   // "not a video"
        }

        public function thumbnail(string $localPath, string $targetPath, float $atSeconds): bool
        {
            return false;
        }
    });

    Storage::disk('media')->put('7/video/huge.mp4', str_repeat("\0", 20 * 1024 * 1024));
    $asset = app(MediaProcessor::class)->register('7/video/huge.mp4', \App\Enums\MediaKind::Video, 'video/mp4');

    expect(app(MediaProcessor::class)->process($asset))->toBe(UploadState::Failed)
        ->and($seen['bytes'])->toBe(20 * 1024 * 1024);   // all 20 MB were written locally first; nothing limits this size
});
