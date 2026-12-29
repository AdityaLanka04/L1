import { institution } from './institutionService';

// Run one import at a time so a large class doesn't launch twelve simultaneous
// OCR jobs. Changing chats stops further requests and all UI updates.
export async function attachClassSources(sectionId, onProgress, active) {
  const path = `/sections/${sectionId}/class-sources`;
  const manifest = await institution(path + '?manifest=true', {});
  if (!active()) return;
  const pending = manifest.pending || [];
  let remaining = pending.length;
  let failed = 0;
  onProgress(manifest.doc_ids || [], remaining, failed);
  for (const id of pending) {
    if (!active()) return;
    let ready = [];
    try {
      const result = await institution(path + '?material_id=' + id, {});
      ready = result.doc_ids || [];
    } catch (error) {
      if ([401, 403].includes(error.status)) throw error;
    }
    if (!active()) return;
    if (!ready.length) failed += 1;
    onProgress(ready, --remaining, failed);
  }
}
