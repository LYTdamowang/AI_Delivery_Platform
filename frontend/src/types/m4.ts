export interface TemplateItem {
  id: number;
  name: string;
  source_kind: string;
  project_kind: string;
  showcase_profile: string;
  tags: string[];
  tech_stack: string[];
  storage_rel_path: string;
  usage_count: number;
  success_rate: number;
  match_score?: number;
}

export type PolicyLayer = 'global' | 'project_type' | 'stack' | 'phase' | 'delivery';

export interface PolicyItem {
  id: number;
  layer: PolicyLayer;
  title: string;
  match_tags: string[];
  content_md: string;
  content_sha256: string;
  is_enabled: boolean;
  priority: number;
  updated_at: string | null;
}
