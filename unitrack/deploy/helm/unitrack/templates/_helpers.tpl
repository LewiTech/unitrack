{{/* Nevkepzes es kozos cimkek. */}}

{{- define "unitrack.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "unitrack.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "unitrack.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 -}}
{{- end -}}

{{/* A kiadas valtozata: digest elsobbseget elvez a tag elott. */}}
{{- define "unitrack.imageRef" -}}
{{- if .Values.image.digest -}}
{{- printf "%s@%s" .Values.image.repository .Values.image.digest -}}
{{- else -}}
{{- printf "%s:%s" .Values.image.repository (default .Chart.AppVersion .Values.image.tag) -}}
{{- end -}}
{{- end -}}

{{/* FIGYELEM: ez CIMKEERTEKKENT is hasznalodik (app.kubernetes.io/version),
     ahol a `:` ERVENYTELEN. A `sha256:` eloteg levagasa nem kozmetika:
     nelkule a telepites ezzel bukik el:
       Job.batch "unitrack-migrate-1" is invalid: metadata.labels:
       Invalid value: "sha256:a160ef4e2292" */}}
{{- define "unitrack.release" -}}
{{- if .Values.image.digest -}}
{{- .Values.image.digest | trimPrefix "sha256:" | trunc 12 -}}
{{- else -}}
{{- default .Chart.AppVersion .Values.image.tag -}}
{{- end -}}
{{- end -}}

{{- define "unitrack.labels" -}}
helm.sh/chart: {{ include "unitrack.chart" . }}
app.kubernetes.io/name: {{ include "unitrack.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ include "unitrack.release" . | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: unitrack
unitrack.io/environment: {{ .Values.environment }}
{{- end -}}

{{- define "unitrack.selectorLabels" -}}
app.kubernetes.io/name: {{ include "unitrack.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "unitrack.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "unitrack.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{/*
  Az alkalmazas kornyezeti valtozoi.
  Minden titok `secretKeyRef`-bol jon: a ConfigMap es az ertekfajlok soha nem
  tartalmaznak titkot, igy a `helm get values` sem szivarogtat.
*/}}
{{- define "unitrack.env" -}}
- name: UNITRACK_ENV
  value: {{ .Values.environment | quote }}
- name: UNITRACK_RELEASE
  value: {{ include "unitrack.release" . | quote }}
- name: UNITRACK_LOG_LEVEL
  value: {{ .Values.config.logLevel | quote }}
- name: UNITRACK_LOG_FORMAT
  value: {{ .Values.config.logFormat | quote }}
- name: UNITRACK_DEBUG
  value: {{ .Values.config.debug | quote }}
- name: UNITRACK_MAX_UPLOAD_BYTES
  # `int64` NELKUL a Helm a nagy szamokat float64-kent kezeli es
  # tudomanyos jelolesben irja ki: 26214400 -> "2.62144e+07".
  # A pydantic ezt nem tudja egessze alakitani, es a migracio elbukik:
  #   max_upload_bytes: Input should be a valid integer,
  #   unable to parse string as an integer [input_value='2.62144e+07']
  value: {{ .Values.config.maxUploadBytes | int64 | quote }}
- name: UNITRACK_REDIS_URL
  value: {{ printf "redis://%s-redis:6379/0" (include "unitrack.fullname" .) | quote }}
- name: UNITRACK_S3_ENDPOINT_URL
  value: {{ printf "http://%s-objectstore:9000" (include "unitrack.fullname" .) | quote }}
- name: UNITRACK_S3_BUCKET
  value: {{ .Values.config.s3Bucket | quote }}
- name: UNITRACK_GITHUB_API_URL
  value: {{ .Values.config.githubApiUrl | quote }}
- name: UNITRACK_GITHUB_SYNC_INTERVAL_MINUTES
  value: {{ .Values.config.githubSyncIntervalMinutes | int64 | quote }}
- name: UNITRACK_SLO_LATENCY_TARGET_MS
  value: {{ .Values.config.sloLatencyTargetMs | int64 | quote }}
- name: UNITRACK_NOTE_PROCESSING_TARGET_SECONDS
  value: {{ .Values.config.noteProcessingTargetSeconds | int64 | quote }}
- name: UNITRACK_FAULT_INJECT
  value: {{ .Values.config.faultInject | quote }}
{{- range $field, $key := .Values.secrets.keys }}
- name: {{ $key }}
  valueFrom:
    secretKeyRef:
      name: {{ $.Values.secrets.existingSecret }}
      key: {{ $key }}
      optional: {{ eq $key "UNITRACK_GITHUB_TOKEN" }}
{{- end }}
{{- end -}}

{{/*
  Az ujraindulast kivalto ellenorzosszegek.
  A ConfigMap valtozasa igy ujrainditja a podokat - enelkul a konfiguracio
  modosulna, de a futo folyamat nem venne tudomast rola.
*/}}
{{- define "unitrack.configChecksum" -}}
checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }}
{{- end -}}
