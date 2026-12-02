# Avatar character workspace

Avatar → **Character** is a standalone sidebar page beside Avatar library,
Pack demo and Assets. Its avatar picker switches packs directly. Opening a
character from the library selects it here, and the selection survives reloads.
Unsaved drafts remain separate for each pack when switching characters.

Avatar library retains gallery/list views, filtering, sorting and the quick
Details pane. Portrait cards show artwork, role, revision, appearance count and
up to three strongest authored traits. **Activate** selects the whole avatar for this session; **Open character** goes
to the Character page. Persona-only packs can be selected without a renderer. Trait
numbers are authored preferences, not skill measurements or invented levels.

The Character workspace provides:

- **Overview:** the selected profile, identity/voice summary, author/license and
  its actual trait values. Values are character preferences, not measured skills.
- **Character:** name, role, narrative, backstory, instructions, speech patterns,
  voice defaults and existing lore. Multiple profiles remain independent.
- **Traits:** grouped 0–100 sliders stored in the pack's original 0–1 units.
  A new group starts at neutral values only after the user adds it.
- **Looks & controls:** choose an appearance, activate it, or open an independent
  preview with the animation module's expression, action, mouth and gaze controls.
  Closing the preview or leaving the panel closes its virtual player.
- **Assets:** browse the pack's files and preview images, video, audio and text.
  Models and executable source are listed. Asset bytes are not rewritten here.
- **Pack settings:** metadata, default profile/appearance, new profiles, validated
  advanced profile/appearance JSON, and read-only source provenance.

**Activate avatar** selects the saved character profile, traits, preferred voice
and appearance together. Character instructions compose over the instance's
standing instructions; they do not overwrite them. **Reload active avatar**
applies saved edits. **Make default** separately chooses the profile and appearance
to restore at startup. A temporary selection does not replace that startup choice.
A stopped runtime stays stopped; an already running runtime is reconfigured through
its existing lifecycle. The character-facing name follows the selected profile.

Conversations, private memory, credentials, model choice and permissions remain
owned by the instance. Pack saving alone never changes the live persona. Hosts
without Operator retain their existing host-owned identity/body-switch contract.

The editor writes only the library's canonical `avatar.yaml`. Draft validation
uses the animation slot's public pack reader in an isolated directory, without
executing pack code. Existing assets and `sources/` remain unchanged. The previous
manifest is backed up in `<project>/.jaeger/pack-backups/<pack>/<revision>.yaml`.
Revision checks reject stale saves. Unsaved drafts survive section changes in the
same window. Source IDs, source metadata and the pack schema/ID cannot be changed
through this editor; packs cannot supply runtime credentials or permissions.

Tests use temporary libraries, not the user's canonical packs. They cover real
save/reload, source preservation, invalid/stale edits, activation, a live preview,
new profiles, draft recovery and narrow layouts. Whole-avatar selection and startup defaults are checked at the shared runtime
configuration boundary; voice quality is not qualified here.
