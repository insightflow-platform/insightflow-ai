import { AuditLog } from '../components/AuditLog'
import { PageHeader } from '../components/legacy'
import { useI18n } from '../context'

export default function AuditPage() {
  const { t } = useI18n()
  return (
    <>
      <PageHeader title={t('nav.audit')} subtitle={t('audit.subtitle')} />
      <AuditLog />
    </>
  )
}
