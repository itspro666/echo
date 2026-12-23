export interface RelatedMemoryVersion {
  related_memory_id: string | null;
}

/** Return the related memory from the latest source-linked conflict event. */
export function getRelatedMemoryId(versions: RelatedMemoryVersion[]): string | null {
  for (let index = versions.length - 1; index >= 0; index -= 1) {
    const relatedId = versions[index].related_memory_id;
    if (relatedId) return relatedId;
  }
  return null;
}
