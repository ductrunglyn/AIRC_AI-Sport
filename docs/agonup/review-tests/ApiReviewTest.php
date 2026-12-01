<?php

use App\Domain\Auth\PasswordRecovery;
use App\Domain\Auth\SecureToken;
use App\Models\Challenge;
use App\Models\ModerationCase;
use App\Models\PasswordResetToken;
use App\Models\Submission;
use App\Models\User;
use App\Models\Vote;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Route;

require_once __DIR__.'/ReviewHelpers.php';

/*
 * Security review 2026-11-04: mobile API (findings T3, T4, T7, T8 and L1, L2, L5, L6, L7).
 * Each test PASSES while the problem exists. See ReviewHelpers.php.
 */

it('[T3] counts votes from brand-new accounts that never confirmed their email', function () {
    [, , , $challenge] = liveArenaChallenge(5);
    $submission = Submission::factory()->create(['challenge_id' => $challenge->id]);

    foreach (range(1, 4) as $i) {   // 4 x (register + sign in) stays under the shared 10-per-minute limit
        $this->postJson('/user/post', ['nickname' => "sock{$i}", 'email' => "sock{$i}@example.test", 'pass' => 'a-good-password'])->assertOk();
        $token = $this->postJson('/user/login', ['email' => "sock{$i}@example.test", 'pass' => 'a-good-password'])->assertOk()->json('token');
        $this->postJson('/items/like', ['idItem' => $submission->id], ['Authorization' => 'Bearer '.$token])->assertOk()->assertJsonPath('active', true);
    }

    expect(User::where('email', 'like', 'sock%')->whereNull('email_verified_at')->count())->toBe(4)
        ->and(Vote::where('submission_id', $submission->id)->where('vote_state', 'valid')->count())->toBe(4);
});

it('[T4] serves the public discovery endpoint without any rate limit', function () {
    foreach (range(1, 100) as $i) {
        $this->getJson('/V2/discovery')->assertOk();
    }

    // Control: the public feed next to it does have a limit (60 per minute).
    foreach (range(1, 60) as $i) {
        $this->getJson('/V2/feed/publicList')->assertOk();
    }
    $this->getJson('/V2/feed/publicList')->assertStatus(429);
});

it('[T4] runs about five queries per feed entry, so one 50-entry page costs hundreds of queries', function () {
    Challenge::factory()->count(50)->create()->each(fn ($c) => Submission::factory()->count(3)->create(['challenge_id' => $c->id]));
    $count = function (callable $request): int {
        DB::flushQueryLog();
        DB::enableQueryLog();
        $request();
        $n = count(DB::getQueryLog());
        DB::disableQueryLog();

        return $n;
    };

    $anonymous = $count(fn () => $this->getJson('/V2/feed/publicList?pageSize=50')->assertOk()->assertJsonCount(50, 'items'));
    $signedIn = $count(fn () => $this->getJson('/items/feed?pageSize=50', rvToken(User::factory()->create()))->assertOk()->assertJsonCount(50, 'items'));
    $discovery = $count(fn () => $this->getJson('/V2/discovery')->assertOk());

    fwrite(STDERR, "\n    [T4] queries per request: publicList?pageSize=50 = {$anonymous}, items/feed?pageSize=50 signed in = {$signedIn}, discovery = {$discovery}\n");
    expect($anonymous)->toBeGreaterThan(200)->and($signedIn)->toBeGreaterThan($anonymous);
});

it('[T7] creates a private app challenge that nobody can ever join', function () {
    $creator = User::factory()->create();
    $id = $this->postJson('/items/post', ['item' => ['title' => 'Friends only', 'description' => 'x', 'videoUrl' => "{$creator->id}/video/p.mp4", 'private' => true], 'weeksActive' => 1], rvToken($creator))
        ->assertOk()->json('item.id');
    $challenge = Challenge::find($id);

    expect($challenge->participation_type->value)->toBe('restricted')->and($challenge->allowedUsers()->count())->toBe(0);

    $friend = User::factory()->create();
    $this->postJson('/items/join', ['item' => ['idItemChallange' => $id, 'videoUrl' => "{$friend->id}/video/j.mp4"]], rvToken($friend))
        ->assertStatus(403)->assertJsonPath('reason', 'not_eligible');

    // No mobile API route can add someone to the list (the only "private" routes check access, they never grant it).
    $privateRoutes = collect(Route::getRoutes()->getRoutes())->map(fn ($r) => $r->uri())->filter(fn ($u) => str_contains(strtolower($u), 'private'))->values()->all();
    expect($privateRoutes)->toEqualCanonicalizing(['V2/privateAccess/challenge', 'V2/privateAccess/validateChallenge']);
});

it('[T8] keeps an old token working after the password is changed', function () {
    $user = User::factory()->create(['email' => 'jwt@example.test']);
    $old = $this->postJson('/user/login', ['email' => 'jwt@example.test', 'pass' => 'password'])->assertOk()->json('token');

    $this->postJson('/user/changepass', ['oldPass' => 'password', 'newPass' => 'a-brand-new-password'], ['Authorization' => 'Bearer '.$old])->assertOk();

    $this->travel(5)->hours();
    $this->getJson('/user/get', ['Authorization' => 'Bearer '.$old])->assertOk()->assertJsonPath('user.id', $user->id);
});

it('[T8] keeps an old token working after a password reset by email', function () {
    $user = User::factory()->create();
    $stolen = rvToken($user);
    $token = SecureToken::make();
    PasswordResetToken::create(['user_id' => $user->id, 'token_hash' => $token['hash'], 'expires_at' => now()->addHour()]);

    expect(app(PasswordRecovery::class)->reset($token['plain'], 'owner-took-it-back'))->toBeTrue();

    $this->getJson('/user/get', $stolen)->assertOk()->assertJsonPath('user.id', $user->id);
});

it('[T8] signs mobile tokens with APP_KEY when JWT_SECRET is not set', function () {
    expect(env('JWT_SECRET'))->toBeNull()->and(config('api.jwt_secret'))->toBe(config('app.key'));
});

it('[L1] reports at most 50 participants for a challenge that has more', function () {
    $challenge = Challenge::factory()->create();
    Submission::factory()->count(55)->create(['challenge_id' => $challenge->id]);

    $this->getJson("/items/get?idItem={$challenge->id}", rvToken(User::factory()->create()))
        ->assertOk()->assertJsonPath('totalParticipants', 50)->assertJsonPath('item.totalParticipants', 50);
});

it('[L2] answers an unreadable finishDate with a server error instead of a validation error', function () {
    $user = User::factory()->create();

    $this->postJson('/V2/publisher/createChallenge', ['item' => ['title' => 't', 'description' => 'd', 'videoUrl' => "{$user->id}/video/a.mp4"], 'finishDate' => 'not-a-date'], rvToken($user))
        ->assertStatus(500);
});

it('[L5] still lists a blocked user among a challenge\'s participants', function () {
    $viewer = User::factory()->create();
    $blocked = User::factory()->create(['username' => 'blocked_person']);
    $challenge = Challenge::factory()->create();
    Submission::factory()->create(['challenge_id' => $challenge->id, 'author_user_id' => $blocked->id]);
    DB::table('user_blocks')->insert(['user_id' => $viewer->id, 'blocked_user_id' => $blocked->id]);

    $this->getJson("/items/get?idItem={$challenge->id}", rvToken($viewer))->assertOk()->assertJsonFragment(['nickname' => 'blocked_person']);
});

it('[L6] accepts a report on an unpublished challenge, which also confirms that the draft exists', function () {
    $draft = Challenge::factory()->draft()->create();
    $user = User::factory()->create();

    $this->postJson('/itemsRepor/post', ['idItem' => $draft->id], rvToken($user))->assertOk()->assertJsonPath('success', true);
    $this->postJson('/itemsRepor/post', ['idItem' => $draft->id + 1000], rvToken($user))->assertStatus(404);

    expect(ModerationCase::where('challenge_id', $draft->id)->exists())->toBeTrue();
});

it('[L7] ranks a creator in topCreators for challenges that moderation removed or hid', function () {
    $creator = User::factory()->create(['username' => 'removed_spammer']);
    Challenge::factory()->count(2)->create(['creator_user_id' => $creator->id, 'global_visibility' => 'removed']);
    Challenge::factory()->create(['creator_user_id' => $creator->id, 'global_visibility' => 'hidden']);
    Challenge::factory()->create();   // someone with one visible challenge

    expect(Challenge::publiclyListed()->where('creator_user_id', $creator->id)->count())->toBe(0);

    $this->getJson('/V2/discovery')->assertOk()
        ->assertJsonPath('topCreators.0.username', 'removed_spammer')
        ->assertJsonPath('topCreators.0.publications', 3);
});
