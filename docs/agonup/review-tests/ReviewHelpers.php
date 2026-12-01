<?php

/*
 * Helpers for the security review tests in this folder (review of commit ef51230, 2026-11-04).
 *
 * The tests in this folder are proofs, not regression tests: each one PASSES while the problem it
 * describes still exists. When a problem is fixed, its test fails; turn it around (assert the safe
 * behaviour) and keep it as a regression test.
 */

use App\Models\User;
use App\Support\Legacy\ApiToken;
use Illuminate\Testing\TestResponse;

function rvToken(User $user): array
{
    return ['Authorization' => 'Bearer '.ApiToken::issue($user)];
}

/** The Livewire snapshot of one component on a page that was loaded over HTTP, exactly as the browser keeps it. */
function rvSnapshot(TestResponse $page, string $component): string
{
    preg_match_all('/wire:snapshot="([^"]+)"/', $page->getContent(), $matches);

    foreach ($matches[1] as $raw) {
        $json = html_entity_decode($raw, ENT_QUOTES | ENT_HTML5);

        if ((json_decode($json, true)['memo']['name'] ?? null) === $component) {
            return $json;
        }
    }

    throw new RuntimeException("No Livewire snapshot for {$component} on this page.");
}

/** Sends one Livewire update request (what the browser sends when a button is pressed on an open page). */
function rvLivewireCall(mixed $test, string $snapshot, string $method, array $params = [], array $updates = []): TestResponse
{
    return $test->postJson(app('livewire')->getUpdateUri(), [
        'components' => [['snapshot' => $snapshot, 'updates' => $updates, 'calls' => [['method' => $method, 'params' => $params, 'metadata' => []]]]],
    ], ['X-Livewire' => '1']);
}
