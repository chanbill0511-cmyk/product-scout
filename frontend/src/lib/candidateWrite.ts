/** A candidate mutation uses the revision captured at its start. */
export type CandidateWrite = <T>(suffix: string, init: RequestInit, expectedRevision?: number) => Promise<T>;
