{{/* An image reference from images.<name>: repository:tag, where an upstream tag carries its digest. */}}
{{- define "railguard.image" -}}
{{- $i := index .root.Values.images .name -}}
{{- printf "%s:%s" $i.repository $i.tag -}}
{{- end -}}

{{- define "railguard.labels" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/part-of: railguard
{{- end -}}

{{- define "railguard.selector" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- end -}}

{{/* One environment variable read from the railguard Secret. */}}
{{- define "railguard.secretEnv" -}}
- name: {{ .env }}
  valueFrom:
    secretKeyRef:
      name: railguard
      key: {{ .key }}
{{- end -}}

{{- define "railguard.postgresEnv" -}}
{{ include "railguard.secretEnv" (dict "env" "POSTGRES_USER" "key" "postgresUser") }}
{{ include "railguard.secretEnv" (dict "env" "POSTGRES_PASSWORD" "key" "postgresPassword") }}
{{ include "railguard.secretEnv" (dict "env" "POSTGRES_DB" "key" "postgresDb") }}
{{- end -}}

{{- define "railguard.s3Env" -}}
{{ include "railguard.secretEnv" (dict "env" "S3_ACCESS_KEY" "key" "s3AccessKey") }}
{{ include "railguard.secretEnv" (dict "env" "S3_SECRET_KEY" "key" "s3SecretKey") }}
{{- end -}}
