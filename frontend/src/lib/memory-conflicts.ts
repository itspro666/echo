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

export interface ReviewableMemory {
  verification_status: string;
}

/**
 * Split memories into the ones the user can act on and the ones awaiting a
 * conflict decision. Disputed memories keep their lifecycle state (`active`)
 * so they stay visible, which means the plain list has to exclude them
 * explicitly — otherwise every disputed memory shows up twice, once with a
 * Confirm action the API refuses.
 */
export function splitMemories<T extends ReviewableMemory>(
  memories: T[],
): { active: T[]; disputed: T[] } {
  const active: T[] = [];
  const disputed: T[] = [];
  for (const memory of memories) {
    if (memory.verification_status === "disputed") disputed.push(memory);
    else active.push(memory);
  }
  return { active, disputed };
}
