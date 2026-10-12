export interface RagRegionBox {
  page: number
  pageLabel: string | null
  bbox: [number, number, number, number] | null
  pageWidth?: number
  pageHeight?: number
  rotation?: number
}

export interface RagSourceSpan extends RagRegionBox {
  charStart: number
  charEnd: number
  textStart: number
  textEnd: number
  regionId?: string | null
  regionType?: string
}

export interface RagProvenance {
  version: string
  sectionPath: string[]
  sectionSource: string | null
  offsetBasis: 'original-page-text'
  sourceSpans: RagSourceSpan[]
  layoutVersion?: string
  chunkType?: 'body' | 'figure' | 'table' | 'aside' | 'unknown'
  regionId?: string
  regionIds?: string[]
  caption?: string
  layoutStatus?: 'confirmed' | 'uncertain'
  regionBoxes?: RagRegionBox[]
  textWarnings?: string[]
  excludedRegions?: { page: number; kind: string; text: string; reason: string; bbox: RagRegionBox['bbox']; charStart: number; charEnd: number }[]
}

export interface RagDocument {
  id: string
  sourceId: string
  fileName: string
  filePath: string
  fileType: string
  fileSize: number
  pageCount: number
  charCount: number
  chunkCount: number
}

export interface RagChunk {
  id: string
  chunkIndex: number
  content: string
  pageStart: number
  pageEnd: number
  provenance?: RagProvenance | null
  charStart: number
  charEnd: number
  tokenCount: number
  embedded: boolean
  embeddingProfileId: string | null
  cleanedContent?: string
  removedLines?: { text: string; reason: string }[]
}

export interface RagHit {
  rank: number
  chunkId: string
  sourceId: string
  docId: string
  fileName: string
  filePath: string
  fileType: string
  pageStart: number
  pageEnd: number
  provenance?: RagProvenance | null
  content: string
  score: number
  denseScore?: number | null
  cosineScore?: number | null
  keywordCoverage?: number
  rerankScore?: number
  removedLines?: { text: string; reason: string }[]
  sparseScore?: number | null
  fusionScore?: number
  url?: string | null
  title?: string | null
}

export interface RagRetrieval {
  question: string
  searchQuery?: string
  queryStrategy?: 'original' | 'context_fallback' | 'rewritten'
  queryRewriteMs?: number
  queryEmbeddingDetails?: {
    coldStart: boolean
    modelLoadMs?: number
    inferenceMs?: number
    device?: string
    workerPid?: number
  }
  sourceIds?: string[] | null
  topK: number
  hits: RagHit[]
  mode: string
  embedAvailable: boolean
  denseBackend: string
  elapsedMs: number
  indexRefreshMs?: number
  faissTotalMs?: number
  vectorDegradedReason?: string
  timingsMs?: {
    configurationMs: number
    queryEmbeddingMs: number
    vectorSearchMs: number
    keywordSearchMs: number
    fallbackScanMs: number
    fusionMs: number
    rerankMs?: number
  }
  embeddingModel?: string
  indexModel?: string
  reason?: string
  denseCandidates?: number
  sparseCandidates?: number
  rerankMode?: string
  rerankFallback?: string
  rerankEvaluated?: number
  cleanedCandidates?: number
  filteredCandidates?: number
  needsReindex?: boolean
  thresholds?: { minCosine: number; minKeywordCoverage: number; minRerankScore: number }
  rejectedCandidates?: {
    chunkId: string; fileName: string; reason: string
    keywordCoverage?: number; cosineScore?: number | null; rerankScore?: number
  }[]
}

export interface RagQueue {
  pending: number
  running: number
  latestJob?: {
    id: string
    status: string
    kind: string
    phase: string
    generationId?: string | null
    updatedAt: number
    error?: string | null
    checkpoint: {
      totalFiles?: number
      processedFiles?: number
      totalChunks?: number
      embeddedChunks?: number
      skippedPaths?: string[]
    }
  }
}
