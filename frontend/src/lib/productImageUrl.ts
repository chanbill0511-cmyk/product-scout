const amazonHosts = new Set(["m.media-amazon.com", "images-na.ssl-images-amazon.com", "images.amazon.com"]);
const supplierHosts = new Set(["cbu01.alicdn.com", "img.1688.com", "img.alicdn.com"]);
const supplierProxy = "/api/v1/supply-chain/proxy-image";

export type ProductImageSource = "amazon" | "1688";

export function productImageUrl(raw: unknown, source: ProductImageSource) {
  if (typeof raw !== "string" || !raw.trim()) return null;
  let value = raw.trim();
  try {
    if (source === "1688" && value.startsWith(`${supplierProxy}?`)) {
      value = new URLSearchParams(value.slice(supplierProxy.length + 1)).get("url") || "";
    }
    const url = new URL(value.startsWith("//") ? `https:${value}` : value.replace(/^http:\/\//i, "https://"));
    const hosts = source === "amazon" ? amazonHosts : supplierHosts;
    if (url.protocol !== "https:" || !hosts.has(url.hostname) || url.username || url.password || url.port) return null;
    const original = url.href;
    return { original, src: source === "1688" ? `${supplierProxy}?url=${encodeURIComponent(original)}` : original };
  } catch {
    return null;
  }
}

export type CandidateImageContext = {
  asin?: string | null;
  target_market: string;
  source?: { kind?: string; image_url?: unknown } | null;
  opportunity_origin?: { primary_reference_snapshot?: { asin?: string; marketplace?: string; source_type?: string; main_image_url?: unknown } | null } | null;
  amazon_official?: { api_snapshots?: unknown[] };
  presentation_image?: { url: string; source: "amazon" };
};

type CatalogImage = { variant?: string; link?: unknown };
type ArchivedCatalog = { asin?: string; marketplace?: string; catalog?: { payload?: {
  asin?: string; images?: { marketplaceId?: string; images?: CatalogImage[] }[];
} } };

function candidateAmazonImage(candidate: CandidateImageContext) {
  const reference = candidate.opportunity_origin?.primary_reference_snapshot;
  if (reference?.asin && reference.asin === candidate.asin && reference.marketplace === candidate.target_market
      && reference.source_type === "OBSERVED" && productImageUrl(reference.main_image_url, "amazon")) {
    return reference.main_image_url;
  }
  if (candidate.asin && candidate.target_market === "US") {
    const snapshots = candidate.amazon_official?.api_snapshots || [];
    for (let index = snapshots.length - 1; index >= 0; index--) {
      const snapshot = snapshots[index] as ArchivedCatalog | null;
      const item = snapshot?.catalog?.payload;
      if (snapshot?.marketplace !== "US" || snapshot.asin !== candidate.asin || item?.asin !== candidate.asin || !Array.isArray(item.images)) continue;
      for (const group of item.images) {
        if ((group?.marketplaceId && group.marketplaceId !== "ATVPDKIKX0DER") || !Array.isArray(group.images)) continue;
        const valid = group.images.filter((image) => productImageUrl(image?.link, "amazon"));
        const main = valid.find((image) => image.variant === "MAIN") || valid[0];
        if (main) return main.link;
      }
    }
  }
  return candidate.presentation_image?.url || null;
}

export function candidateImage(candidate: CandidateImageContext): { source: ProductImageSource; url: unknown; fallbackAmazon?: unknown } {
  const amazon = candidateAmazonImage(candidate);
  if (candidate.source?.kind === "CAPTURE" && productImageUrl(candidate.source.image_url, "1688")) {
    return { source: "1688", url: candidate.source.image_url, fallbackAmazon: amazon };
  }
  return { source: "amazon", url: amazon };
}
