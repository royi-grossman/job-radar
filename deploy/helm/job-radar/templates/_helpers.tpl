{{/* Names. The full name is cut to 40 characters: suffixes such as -worker-greenhouse or
-migrate-<hash> must still fit in the 63 characters of a Kubernetes name. */}}
{{- define "job-radar.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "job-radar.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 40 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 40 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 40 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "job-radar.selectorLabels" -}}
app.kubernetes.io/name: {{ include "job-radar.name" .ctx }}
app.kubernetes.io/instance: {{ .ctx.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "job-radar.labels" -}}
{{ include "job-radar.selectorLabels" . }}
app.kubernetes.io/managed-by: {{ .ctx.Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .ctx.Chart.Name .ctx.Chart.Version | replace "+" "_" }}
{{- end -}}

{{- define "job-radar.image" -}}
{{- printf "%s:%s" .Values.image.repository .Values.image.tag -}}
{{- end -}}

{{- define "job-radar.secretName" -}}
{{- default (include "job-radar.fullname" .) .Values.secrets.existingSecret -}}
{{- end -}}

{{/* Where the services are: inside the release with infra.enabled, else the values. */}}
{{- define "job-radar.dbHost" -}}
{{- if .Values.infra.enabled }}{{ include "job-radar.fullname" . }}-postgres{{ else }}{{ required "database.host is required when infra.enabled is false" .Values.database.host }}{{ end -}}
{{- end -}}

{{- define "job-radar.dbPort" -}}
{{- if .Values.infra.enabled }}5432{{ else }}{{ .Values.database.port }}{{ end -}}
{{- end -}}

{{- define "job-radar.s3Endpoint" -}}
{{- if .Values.infra.enabled }}http://{{ include "job-radar.fullname" . }}-s3:8333{{ else }}{{ required "s3.endpoint is required when infra.enabled is false" .Values.s3.endpoint }}{{ end -}}
{{- end -}}

{{- define "job-radar.kafkaServers" -}}
{{- if .Values.infra.enabled }}{{ include "job-radar.fullname" . }}-kafka:9092{{ else }}{{ required "kafka.bootstrapServers is required when infra.enabled is false" .Values.kafka.bootstrapServers }}{{ end -}}
{{- end -}}

{{- define "job-radar.redisUrl" -}}
{{- if .Values.infra.enabled }}redis://{{ include "job-radar.fullname" . }}-redis:6379/0{{ else }}redis://{{ required "redis.host is required when infra.enabled is false and polling.enabled is true" .Values.redis.host }}:{{ .Values.redis.port }}/{{ .Values.redis.db }}{{ end -}}
{{- end -}}

{{/* A database URL; the password stays out of the manifest: Kubernetes fills in $(VAR). */}}
{{- define "job-radar.dbUrl" -}}
postgresql+psycopg://{{ .user }}:$({{ .passwordVar }})@{{ include "job-radar.dbHost" .ctx }}:{{ include "job-radar.dbPort" .ctx }}/{{ .ctx.Values.database.name }}
{{- end -}}

{{- define "job-radar.secretEnv" -}}
- name: {{ .var }}
  valueFrom:
    secretKeyRef:
      name: {{ include "job-radar.secretName" .ctx }}
      key: {{ .key }}
{{- end -}}

{{/* Environment of an application container. `uses` picks the credentials it gets. */}}
{{- define "job-radar.env" -}}
{{- $c := .ctx -}}
{{- range $use := .uses }}
{{- if eq $use "owner" }}
{{ include "job-radar.secretEnv" (dict "ctx" $c "var" "POSTGRES_PASSWORD" "key" "postgres-password") }}
- name: RADAR_DB_OWNER_URL
  value: {{ include "job-radar.dbUrl" (dict "ctx" $c "user" $c.Values.database.ownerUser "passwordVar" "POSTGRES_PASSWORD") | quote }}
{{- else if eq $use "core" }}
{{ include "job-radar.secretEnv" (dict "ctx" $c "var" "APP_CORE_PASSWORD" "key" "core-password") }}
- name: RADAR_DB_CORE_URL
  value: {{ include "job-radar.dbUrl" (dict "ctx" $c "user" $c.Values.database.coreUser "passwordVar" "APP_CORE_PASSWORD") | quote }}
{{- else if eq $use "api" }}
{{ include "job-radar.secretEnv" (dict "ctx" $c "var" "APP_API_PASSWORD" "key" "api-password") }}
- name: RADAR_DB_API_URL
  value: {{ include "job-radar.dbUrl" (dict "ctx" $c "user" $c.Values.database.apiUser "passwordVar" "APP_API_PASSWORD") | quote }}
{{- else if eq $use "s3" }}
{{ include "job-radar.secretEnv" (dict "ctx" $c "var" "RADAR_S3_ACCESS_KEY" "key" "s3-access-key") }}
{{ include "job-radar.secretEnv" (dict "ctx" $c "var" "RADAR_S3_SECRET_KEY" "key" "s3-secret-key") }}
{{- end }}
{{- end }}
{{- end -}}

{{- define "job-radar.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "job-radar.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
runAsNonRoot: true
capabilities:
  drop: [ALL]
{{- end -}}

{{/* One container of the application image. Arguments: ctx, name, command, uses, extraEnv, mounts. */}}
{{- define "job-radar.container" -}}
- name: {{ .name }}
  image: {{ include "job-radar.image" .ctx | quote }}
  imagePullPolicy: {{ .ctx.Values.image.pullPolicy }}
  command: {{ toJson .command }}
  envFrom:
    - configMapRef:
        name: {{ include "job-radar.fullname" .ctx }}
  env:
    {{- include "job-radar.env" (dict "ctx" .ctx "uses" .uses) | nindent 4 }}
    {{- with .extraEnv }}
    {{- toYaml . | nindent 4 }}
    {{- end }}
  {{- with .ports }}
  ports:
    {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with .probes }}
  {{- toYaml . | nindent 2 }}
  {{- end }}
  resources:
    {{- toYaml .resources | nindent 4 }}
  securityContext:
    {{- include "job-radar.containerSecurityContext" .ctx | nindent 4 }}
  volumeMounts:
    - name: tmp
      mountPath: /tmp
    {{- with .mounts }}
    {{- toYaml . | nindent 4 }}
    {{- end }}
{{- end -}}

{{/* The pod spec shared by every workload, Job and test. */}}
{{- define "job-radar.podSpec" -}}
automountServiceAccountToken: false
enableServiceLinks: false
terminationGracePeriodSeconds: {{ .grace }}
{{- with .ctx.Values.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
securityContext:
  {{- include "job-radar.podSecurityContext" .ctx | nindent 2 }}
{{- if .needs }}
initContainers:
  {{- include "job-radar.container" (dict "ctx" .ctx "name" "wait" "command" (concat (list "python" "/scripts/wait_ready.py") .needs) "uses" (list (ternary "api" "core" (eq .db "api"))) "mounts" (list (dict "name" "scripts" "mountPath" "/scripts" "readOnly" true)) "resources" .ctx.Values.waitResources) | nindent 2 }}
{{- end }}
containers:
  {{- .containers | nindent 2 }}
volumes:
  - name: tmp
    emptyDir: {}
  - name: scripts
    configMap:
      name: {{ include "job-radar.fullname" .ctx }}-scripts
  {{- with .volumes }}
  {{- toYaml . | nindent 2 }}
  {{- end }}
{{- end -}}

{{/*
A Deployment of the application image. Arguments: ctx, name, replicas (nil: not set),
strategy, grace, command, uses, db (core or api), needs (checks of wait_ready.py), extraEnv,
ports, probes, mounts, volumes, resources.
*/}}
{{- define "job-radar.deployment" -}}
{{- $ctx := .ctx -}}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ include "job-radar.fullname" $ctx }}-{{ .name }}
  labels:
    {{- include "job-radar.labels" (dict "ctx" $ctx "component" .name) | nindent 4 }}
spec:
  {{- if not (kindIs "invalid" .replicas) }}
  replicas: {{ .replicas }}
  {{- end }}
  strategy:
    type: {{ .strategy | default "RollingUpdate" }}
  selector:
    matchLabels:
      {{- include "job-radar.selectorLabels" (dict "ctx" $ctx "component" .name) | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "job-radar.selectorLabels" (dict "ctx" $ctx "component" .name) | nindent 8 }}
      annotations:
        checksum/config: {{ include (print $ctx.Template.BasePath "/configmap.yaml") $ctx | sha256sum }}
    spec:
      {{- include "job-radar.podSpec" (dict "ctx" $ctx "grace" .grace "needs" .needs "db" .db "volumes" .volumes "containers" (include "job-radar.container" (dict "ctx" $ctx "name" .name "command" .command "uses" .uses "extraEnv" .extraEnv "ports" .ports "probes" .probes "mounts" .mounts "resources" .resources))) | nindent 6 }}
{{- end -}}
