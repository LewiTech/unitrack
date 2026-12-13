variable "cluster_name" {
  description = "A k3d klaszter neve"
  type        = string
  default     = "unitrack"
}

variable "agent_count" {
  description = "Munkas node-ok szama a vezerlo mellett"
  type        = number
  default     = 1
}

variable "http_port" {
  description = "A gazdagep portja, ami a klaszter ingressere mutat"
  type        = number
  default     = 8080
}

variable "k3s_version" {
  description = "A k3s valtozata, rogzitve a reprodukalhatosag miatt"
  type        = string
  default     = "v1.31.5-k3s1"
}

variable "argocd_version" {
  description = "Az Argo CD Helm chart valtozata"
  type        = string
  default     = "8.5.11"
}
