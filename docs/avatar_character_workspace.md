# Avatar character workspace

Avatar → Avatar library retains gallery/list views and the quick Details pane.
Each card and row has an **Open character** action. The workspace provides:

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

**Activate avatar** uses the existing body switch and saves the appearance for the
next launch. **Reload active avatar** reloads saved appearance changes. Activation
in Operator does not replace its persona, conversation or permissions. **Use saved
persona in chat** is separate and explicitly replaces standing instructions, with
an optional preferred voice change through the existing chat configuration path.
Hosts without Operator keep their existing persona policy; the apply button is
unavailable there.

The editor writes only the library's canonical `avatar.yaml`. Draft validation
uses the animation slot's public pack reader in an isolated directory, without
executing pack code. Existing assets and `sources/` remain unchanged. The previous
manifest is backed up in `<project>/.jaeger/pack-backups/<pack>/<revision>.yaml`.
Revision checks reject stale saves. Unsaved drafts survive section changes in the
same window. Source IDs, source metadata and the pack schema/ID cannot be changed
through this editor; packs cannot supply runtime credentials or permissions.

Tests use temporary libraries, not the user's canonical packs. They cover real
save/reload, source preservation, invalid/stale edits, activation, a live preview,
new profiles, draft recovery and narrow layouts. Applying a persona is checked at
the shared runtime configuration boundary; voice quality is not qualified here.
