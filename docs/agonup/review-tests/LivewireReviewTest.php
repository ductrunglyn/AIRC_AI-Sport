<?php

use App\Models\ArenaCycle;
use App\Models\CapacityRequest;
use App\Models\Organization;
use App\Models\OrganizationMembership;
use App\Models\StaffAssignment;
use Livewire\Livewire;

require_once __DIR__.'/ReviewHelpers.php';

/*
 * Security review 2026-11-04: Livewire requests (findings T9 and L3).
 *
 * These tests load the page over HTTP, keep its Livewire snapshot like the browser does, then send the
 * same /livewire-.../update request the browser sends when a button is pressed. Livewire re-runs only its
 * "persistent" middleware on those requests; 'org', 'staff' and 'staff.2fa' are not registered as
 * persistent (bootstrap/app.php), so they never run again after the page has loaded.
 * Each test PASSES while the problem exists. See ReviewHelpers.php.
 */

it('[T9] lets a member whose access was revoked keep exporting the client analytics from an open tab', function () {
    [$organization, $member] = clientWithCoverage();
    $snapshot = rvSnapshot($this->actingAs($member)->get("/o/{$organization->id}/analytics")->assertOk(), 'pages::client.analytics');

    OrganizationMembership::where('organization_id', $organization->id)->where('user_id', $member->id)->update(['membership_state' => 'revoked']);
    $this->actingAs($member)->get("/o/{$organization->id}/analytics")->assertNotFound();   // control: the page itself is closed

    $download = rvLivewireCall($this, $snapshot, 'export')->assertOk()->json('components.0.effects.download');

    expect($download['name'])->toBe('agonup-analytics.csv')
        ->and(base64_decode($download['content']))->toContain('Accepted submissions');
});

it('[T9] still refuses writes from that open tab, because actions re-check access themselves (control)', function () {
    [$organization, $member, $arena] = activeArena();
    app(\App\Domain\Arenas\ManageArenas::class)->activate($member, $arena);
    $cycle = ArenaCycle::where('arena_id', $arena->id)->firstOrFail();
    $snapshot = rvSnapshot($this->actingAs($member)->get("/o/{$organization->id}/usage")->assertOk(), 'pages::client.usage');

    OrganizationMembership::where('organization_id', $organization->id)->where('user_id', $member->id)->update(['membership_state' => 'revoked']);

    rvLivewireCall($this, $snapshot, 'request', [$cycle->id])->assertForbidden();
    expect(CapacityRequest::count())->toBe(0);
});

it('[T9] lets a staff member whose assignment was revoked keep reading and exporting admin analytics for every client', function () {
    $staff = staffUser('commercial');
    $snapshot = rvSnapshot($this->actingAs($staff)->get('/admin/analytics')->assertOk(), 'pages::admin.analytics.index');

    StaffAssignment::where('user_id', $staff->id)->update(['assignment_state' => 'revoked']);
    $this->actingAs($staff)->get('/admin/analytics')->assertForbidden();   // control: the page itself is closed
    Organization::factory()->create(['name' => 'Client created after the revocation']);

    $response = rvLivewireCall($this, $snapshot, 'export')->assertOk();
    expect($response->json('components.0.effects.download.name'))->toBe('agonup-analytics.csv');

    // Any re-render returns fresh data too, here the list of all client organizations.
    rvLivewireCall($this, $snapshot, '$refresh')->assertOk()->assertSee('Client created after the revocation');
});

it('[L3] crashes with a server error when a signed-out visitor presses Accept on an invitation', function () {
    expect(fn () => Livewire::test('pages::auth.invitation', ['token' => 'any-token'])->call('accept'))->toThrow(TypeError::class);
});

it('[L3] saves the Livewire endpoint as the page to return to after signing in', function () {
    $snapshot = rvSnapshot($this->get('/invitations/any-token')->assertOk(), 'pages::auth.invitation');
    expect(session('url.intended'))->toEndWith('/invitations/any-token');

    rvLivewireCall($this, $snapshot, '$refresh')->assertOk();

    expect(session('url.intended'))->toBe(url(app('livewire')->getUpdateUri()));
});
