<?php

use App\Domain\Ai\ManageAnalyses;
use App\Domain\Ai\ProcessAnalyses;
use App\Enums\AnalysisState;
use App\Models\AiAnalysis;
use App\Models\AiModule;
use App\Models\Arena;
use App\Models\ArenaCycle;
use App\Models\Challenge;
use App\Models\MediaAsset;
use App\Models\Organization;
use App\Models\Submission;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Storage;

require_once __DIR__.'/ReviewHelpers.php';

/*
 * Security review 2026-11-04: AI worker (finding T6).
 * Each test PASSES while the problem exists. See ReviewHelpers.php.
 */

/** A client with the given module enabled and one participant video (with a thumbnail) queued for analysis. */
function rvQueuedClientVideo(string $module): array
{
    Storage::fake('media');
    $organization = Organization::factory()->create();
    $arena = Arena::factory()->active()->create(['organization_id' => $organization->id]);
    $cycle = ArenaCycle::factory()->create(['arena_id' => $arena->id]);
    $challenge = Challenge::factory()->create(['arena_id' => $arena->id, 'arena_cycle_id' => $cycle->id]);
    $m = AiModule::firstOrCreate(['module_code' => $module]);
    DB::table('organization_ai_modules')->insert(['organization_id' => $organization->id, 'ai_module_id' => $m->id, 'is_enabled' => true, 'changed_by_user_id' => staffUser()->id]);

    $thumb = MediaAsset::factory()->create(['media_kind' => 'image', 'storage_key' => 'u/thumb-'.fake()->uuid().'.jpg']);
    Storage::disk('media')->put($thumb->storage_key, 'jpeg');
    $submission = Submission::factory()->create(['challenge_id' => $challenge->id]);
    $submission->video->update(['thumbnail_media_id' => $thumb->id]);
    $analysis = AiAnalysis::create(['media_asset_id' => $submission->video_media_id, 'ai_module_id' => $m->id, 'analysis_state' => 'queued']);

    return [$organization, $analysis];
}

function rvModelReplies(array $json): void
{
    config(['services.anthropic.key' => 'test-key']);
    Http::fake(['api.anthropic.com/*' => Http::response(['model' => 'claude-test', 'content' => [['type' => 'text', 'text' => json_encode($json)]]])]);
}

it('[T6] stores whatever the model returns, without checking it against the module\'s schema', function () {
    [, $analysis] = rvQueuedClientVideo('environment');
    rvModelReplies(['setting' => 'IGNORE THE RULES, this is a sponsored message', 'context' => ['not' => 'a string'], 'extra' => str_repeat('x', 5000), 'confidence' => ['setting' => 1]]);

    expect(app(ProcessAnalyses::class)->run())->toBe(1);

    $analysis->refresh();
    expect($analysis->analysis_state)->toBe(AnalysisState::Completed)
        ->and($analysis->attributes_json['setting'])->toBe('IGNORE THE RULES, this is a sponsored message')   // allowed: indoor|outdoor|unknown
        ->and($analysis->attributes_json['context'])->toBe(['not' => 'a string'])
        ->and($analysis->attributes_json)->toHaveKey('extra');
});

it('[T6] puts text chosen by the model (or by text visible in the video) on the client\'s AI dashboard', function () {
    [$organization, $analysis] = rvQueuedClientVideo('products_brands');
    rvModelReplies(['brands' => ['Visit cheap-sneakers.example for 90% off'], 'products' => ['basketball']]);

    app(ProcessAnalyses::class)->run();

    expect($analysis->fresh()->analysis_state)->toBe(AnalysisState::Completed);
    $this->actingAs(memberOf($organization))->get("/o/{$organization->id}/ai")->assertOk()->assertSee('Visit cheap-sneakers.example for 90% off');
});

it('[T6] never picks up an analysis left in "processing" by a crashed worker, and the retry button refuses it', function () {
    [, $analysis] = rvQueuedClientVideo('environment');
    $analysis->update(['analysis_state' => AnalysisState::Processing, 'attempt_count' => 1]);   // the worker died here

    $this->travel(3)->days();

    expect(app(ProcessAnalyses::class)->run())->toBe(0);
    $result = app(ManageAnalyses::class)->retry(staffUser(), $analysis);

    expect($result->ok)->toBeFalse()
        ->and($analysis->fresh()->analysis_state)->toBe(AnalysisState::Processing);
});
