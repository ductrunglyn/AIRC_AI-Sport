<?php

use App\Models\Arena;
use App\Models\ArenaCycle;
use App\Models\Challenge;
use App\Models\Organization;
use App\Models\User;
use Livewire\Livewire;

require_once __DIR__.'/ReviewHelpers.php';

/*
 * Security review 2026-11-04: separation between client organizations (findings T1, T2).
 * Each test PASSES while the problem exists. See ReviewHelpers.php.
 */

/** Client A (the attacker, a normal member) and client B (another brand with an unpublished challenge). */
function rvTwoClients(): array
{
    [$orgA, $memberA] = clientWithCoverage();
    $orgB = Organization::factory()->create(['name' => 'Rival Brand']);
    $arenaB = Arena::factory()->active()->create(['organization_id' => $orgB->id]);
    $cycleB = ArenaCycle::factory()->create(['arena_id' => $arenaB->id, 'cycle_number' => 7, 'starts_at' => '2026-10-20 08:00:00']);
    $draftB = Challenge::factory()->draft()->create(['arena_id' => $arenaB->id, 'arena_cycle_id' => $cycleB->id, 'title' => 'SECRET spring launch challenge']);

    return [$orgA, $memberA, $arenaB, $cycleB, $draftB];
}

it('[T1] shows another organization\'s unpublished challenge titles on the AI page through ?arena=', function () {
    [$orgA, $memberA, $arenaB, , $draftB] = rvTwoClients();

    // Control: B's Arena is correctly closed to A everywhere else.
    $this->actingAs($memberA)->get("/o/{$orgA->id}/arenas/{$arenaB->id}")->assertNotFound();
    $this->actingAs($memberA)->get("/o/{$orgA->id}/ai")->assertOk()->assertDontSee($draftB->title);

    $this->actingAs($memberA)->get("/o/{$orgA->id}/ai?arena={$arenaB->id}")->assertOk()->assertSee($draftB->title);
});

it('[T1] lists another organization\'s cycles on the analytics, submissions, report and AI pages through ?arena=', function () {
    [$orgA, $memberA, $arenaB] = rvTwoClients();

    foreach (['analytics', 'submissions', 'report', 'ai'] as $page) {
        $this->actingAs($memberA)->get("/o/{$orgA->id}/{$page}")->assertOk()->assertDontSee('Cycle #7');
        $this->actingAs($memberA)->get("/o/{$orgA->id}/{$page}?arena={$arenaB->id}")->assertOk()->assertSee('Cycle #7');
    }

    // Analytics and the sponsor report also show the cycle's start date.
    $this->actingAs($memberA)->get("/o/{$orgA->id}/analytics?arena={$arenaB->id}")->assertSee('Cycle #7 · 2026-10-20');
    $this->actingAs($memberA)->get("/o/{$orgA->id}/report?arena={$arenaB->id}")->assertSee('Cycle #7 · 2026-10-20');
});

it('[T2] lets any client member check whether an email has an AgonUp account and learn its username', function () {
    [$orgA, $memberA] = clientWithCoverage();
    completeDraft($orgA, $memberA);   // the challenge form needs an Arena
    $stranger = User::factory()->create(['email' => 'private.person@example.test', 'username' => 'pp_hidden_handle']);

    $form = fn () => Livewire::actingAs($memberA)->test('pages::client.challenges.form', ['organization' => $orgA])->set('participation', 'restricted');

    $form()->set('allowedInput', 'nobody@example.test')->call('addAllowed')
        ->assertHasErrors('allowedInput');   // "No AgonUp account matches": this email has no account

    $form()->set('allowedInput', 'private.person@example.test')->call('addAllowed')
        ->assertHasNoErrors()
        ->assertSee('pp_hidden_handle');   // this email has an account, and this is its username

    expect($stranger->memberships()->count())->toBe(0);   // the person has no link to this client at all
});

it('[T2] reveals the username behind any user id when allowedIds is edited in the browser', function () {
    [$orgA, $memberA] = clientWithCoverage();
    completeDraft($orgA, $memberA);
    $ids = User::factory()->count(3)->sequence(['username' => 'enum_one'], ['username' => 'enum_two'], ['username' => 'enum_three'])->create()->pluck('id')->all();

    Livewire::actingAs($memberA)->test('pages::client.challenges.form', ['organization' => $orgA])
        ->set('participation', 'restricted')
        ->set('allowedIds', $ids)
        ->assertSee('enum_one')->assertSee('enum_two')->assertSee('enum_three');
});
