<?php

use App\Domain\Arenas\ManageArenas;
use App\Domain\Legacy\ImportLegacy;
use App\Models\User;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;
use Illuminate\Support\Facades\Schema;

require_once __DIR__.'/ReviewHelpers.php';

/*
 * Security review, second pass (2026-11-06): areas not read in the first pass.
 * Findings C4 (legacy import), T13 (recovery codes) and L8 (link schemes). Each test PASSES while the problem
 * exists. See ReviewHelpers.php.
 */

/** A legacy database with one Users row, on an in-memory SQLite connection so the test database is untouched. */
function rvLegacyUsers(array $row): void
{
    config(['database.connections.rv_legacy' => ['driver' => 'sqlite', 'database' => ':memory:', 'prefix' => '']]);
    DB::purge('rv_legacy');
    Schema::connection('rv_legacy')->create('Users', function ($t) {
        $t->integer('id')->primary();
        foreach (['nickname', 'email', 'pass', 'bio', 'urlPhoto', 'name', 'surname', 'country'] as $c) {
            $t->string($c)->nullable();
        }
        $t->dateTime('creationDate')->nullable();
        $t->boolean('deleted')->default(false);
    });
    DB::connection('rv_legacy')->table('Users')->insert($row);
}

it('[C4] legacy:import overwrites an existing backoffice account that has the same id, and its new owner signs in as staff', function () {
    $admin = staffUser('administrator');
    $admin->forceFill(['email' => 'ops@agonup.test', 'password_hash' => Hash::make('staff-password')])->save();

    // An ordinary app user of the old platform who happens to have the same numeric id.
    rvLegacyUsers(['id' => $admin->id, 'nickname' => 'oldappuser', 'email' => 'old.user@example.com',
        'pass' => Hash::make('old-app-password'), 'creationDate' => '2021-01-01 00:00:00', 'deleted' => false]);

    $import = new ImportLegacy('rv_legacy');
    $import->run(false, ['users']);

    $row = User::find($admin->id);
    expect($row->email)->toBe('old.user@example.com')            // the staff account now carries the legacy user's email
        ->and(Hash::check('old-app-password', $row->password_hash))->toBeTrue()
        ->and(DB::table('staff_assignments')->where('user_id', $admin->id)->where('role_code', 'administrator')->exists())->toBeTrue()
        ->and($import->report['users'] ?? 0)->toBe(1)
        ->and($import->warnings)->toBe([]);                       // and nothing warned about it

    // The legacy user signs in to the backoffice with the old app password and reaches the admin area.
    $this->post('/login', ['email' => 'old.user@example.com', 'password' => 'old-app-password']);
    $this->assertAuthenticatedAs($row);
    $this->get('/admin')->assertOk();

    // The real staff member is locked out.
    auth()->logout();
    $this->post('/login', ['email' => 'ops@agonup.test', 'password' => 'staff-password']);
    $this->assertGuest();
});

it('[T13] shows the 2FA recovery codes to anyone holding the session, with no password confirmation', function () {
    $staff = staffUser('administrator');
    $staff->forceFill([
        'two_factor_secret' => encrypt('JBSWY3DPEHPK3PXP'),
        'two_factor_recovery_codes' => encrypt(json_encode(['rvcode-11111-aaaaa', 'rvcode-22222-bbbbb'])),
        'two_factor_confirmed_at' => now(),
    ])->save();

    // Fortify's own endpoint for the same codes asks for the password first (control).
    $this->actingAs($staff)->getJson('/user/two-factor-recovery-codes')->assertStatus(423);

    // The custom Security page prints them on every visit.
    $this->actingAs($staff)->get('/security')->assertOk()->assertSee('rvcode-11111-aaaaa')->assertSee('rvcode-22222-bbbbb');
});

it('[L8] accepts javascript: links as the Arena sponsor and external link', function () {
    [$organization, $member, $arena] = activeArena();

    $result = app(ManageArenas::class)->update($member, $arena, [
        'sponsor_url' => 'javascript://agonup.com/%0Aalert(document.domain)',
        'external_url' => 'javascript://x/%0Afetch(1)',
    ]);

    expect($result->ok)->toBeTrue()
        ->and($arena->refresh()->sponsor_url)->toStartWith('javascript:')
        ->and($arena->external_url)->toStartWith('javascript:');
});
