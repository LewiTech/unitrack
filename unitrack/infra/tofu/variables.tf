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
  default     = "10.20.9"
}

variable "k3s_args" {
  description = "Extra k3s szerver-kapcsolok"
  type        = list(string)

  # A beepitett halozati szabaly-vezerlo (kube-router) KIKAPCSOLVA.
  #
  # Miert: a vezerlo iptables-szabalyokat szur be, amihez az `xt_comment`
  # kernelmodul kell. Ha az hianyzik (ujabb kerneleken gyakori), a vezerlo
  # PANICKEL, es magaval viszi a teljes k3s szervert - a klaszter
  # vegtelen ujrainditasi ciklusba kerul:
  #
  #   network_policy_controller.go:407] Failed to run iptables command
  #   Warning: Extension comment revision 0 not supported, missing kernel module?
  #   panic: ...
  #
  # A chart NEM hasznal NetworkPolicy-t, igy a vezerlo semmit nem szolgal ki.
  # Ha valakinek megis kell, ket lehetosege van:
  #   * `sudo modprobe xt_comment` a gazdagepen, es ezt a kapcsolot kivenni,
  #   * vagy egy valodi CNI-t telepiteni (Calico, Cilium) a k3d-be.
  # A flannel alapertelmezett modja VXLAN-eszkozt hoz letre; ha a kernelben
  # nincs VXLAN-tamogatas, a flannel kilep es magaval viszi a k3s szervert.
  # A host-gw sima utvonalakat hasznal - a k3d node-ok egy Docker-halozaton
  # vannak, igy ez eleg, es semmilyen kernelmodult nem igenyel.
  # A kubelet alapertelmezetten mar 10% szabad hely alatt "disk-pressure"
  # taintet tesz a node-ra, amitol EGYETLEN pod sem utemezheto:
  #   0/2 nodes are available: 2 node(s) had untolerated taint
  #   {node.kubernetes.io/disk-pressure: }
  # Fejlesztoi gepen a 90%-nal teltebb lemez megszokott, egy eldobhato k3d
  # klaszternek viszont nincs szuksege ekkora tartalekra. 5%-ra visszuk le.
  default = [
    "--disable-network-policy@server:*",
    "--flannel-backend=host-gw@server:*",
    "--kubelet-arg=eviction-hard=nodefs.available<5%,imagefs.available<5%@all:*",
  ]
}
