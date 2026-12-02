# Whole avatars and desktop Deep Think

An avatar package owns the character profile, narrative, authored traits, preferred
voice, appearances and assets. The runtime instance owns its conversations, memory,
credentials, tools and permissions. Selecting a package cannot grant a tool or
replace the instance's security policy. See [Character workspace](avatar_character_workspace.md).

## Deep Think

Agent space → Proposals runs the existing Deep Think planner, executor and verifier
through Operator's primary worker. It is not a second primary agent or model server.
Approve a proposal, then choose **Run Deep Think**. The stages are visible, its plan
is saved before execution, and its task receipt contains the final response and
verification outcome. Plan artifacts are stored in `memory/deepthink_plans`.

Each attempt uses a separate conversation and only that request's successful tool
receipts count as evidence. A final answer admitting failure cannot pass. General
work requires an observed change; skill-review tasks additionally require a new
recorded skill revision. An unverified task can receive one informed retry. These
checks do not establish semantic correctness or train neural-model weights.

Automatic processing is off initially. The controls enable approved work while
idle, with a cooldown and hourly limit. **Stop & pause** cancels work and persists
the paused setting. Cancellation does not automatically retry. A model override
uses the current provider and credentials; local models can specify a GGUF path.
The chat model is restored afterwards, including after execution failure. Inference
stays serialized through the existing worker and tools retain their permissions.

Deep sleep (unload, suspend and automatic wake), resource-aware admission, and a
complete autonomous benchmark/promote/rollback lifecycle remain separate work.
Schedules still require a running service.

## Instance archives

Settings → Data controls creates, downloads, imports, reviews and stages instance
ZIP archives. They include persisted instance configuration, conversations, memory,
workspace files and local skills. SQLite files are copied using their snapshot API.
External avatar libraries and model installations remain references, not copies.
Caches, model-weight folders and symlinks are excluded. Credentials are excluded
unless explicitly selected; archives are private and unencrypted.

Import validates the manifest, file sizes, checksums and paths before staging.
Restore applies only on the next launch, before databases open. The previous
instance is retained beside the restored instance for recovery. Existing credentials
are retained when the archive excludes them. Background automation starts paused.
A staged restore can be cancelled before quitting. Limits: 1 GB and 50,000 files.

## Additional integrations

Home Assistant and fal.ai appear in the existing integration browser with list,
card and detail views. Both use the existing connection settings, credential
references, tool grants and runtime admission policy. They start disabled.

Home Assistant permits explicit entity IDs and domain/service names. Calls cannot
replace the granted target with an area, device or other entity. The connection
check is read-only. The API contract is the official
[Home Assistant REST documentation](https://contributors.home-assistant.io/core/internals/rest-api/).

fal supports submission, status, result and cancellation for explicitly allowed
model endpoints. Submissions use the operator's paid account; connection testing
queries pricing and does not submit a generation. Queue request IDs are returned
for later inspection, without automatic resubmission. See the official
[queue](https://fal.ai/docs/documentation/model-apis/inference/queue) and
[pricing](https://fal.ai/docs/documentation/model-apis/pricing) contracts.

Tests simulate these services. This pass did not operate Home Assistant devices or
submit paid generations. Neither adapter creates a listener or second agent.

## Desktop backend recovery

The native desktop monitors only the backend process it launched. An unexpected
exit is logged with its exit code and restarts the HTTP/settings/chat surface;
inference is left stopped so work is not replayed. Choose Start / reload agent to
resume. Recovery is bounded to three restarts in ten minutes. A backend started
by another host is neither restarted nor killed by this supervisor.
