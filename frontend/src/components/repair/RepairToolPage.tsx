import { Suspense, lazy } from 'react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ListChecks, ScanSearch, ShieldCheck, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { PageHeader } from '@/components/layout/PageHeader';
import { FormSkeleton } from '@/components/shared/PageSkeleton';
import { NewVideosNote } from './NewVideosNote';
import { useRepairLanguage } from './RepairLanguage';
import type { RepairTool } from './repairTools';

const Panels = {
  damaged: lazy(() =>
    import('./SubtitleRepairPanel').then(m => ({ default: m.SubtitleRepairPanel }))
  ),
  'wrong-episode': lazy(() =>
    import('./WrongEpisodePanel').then(m => ({ default: m.WrongEpisodePanel }))
  ),
  'duplicate-dialogue': lazy(() =>
    import('./DuplicateDialoguePanel').then(m => ({ default: m.DuplicateDialoguePanel }))
  ),
  'language-agreement': lazy(() =>
    import('./LanguageAgreementPanel').then(m => ({ default: m.LanguageAgreementPanel }))
  ),
  'sign-cues': lazy(() => import('./SignCuePanel').then(m => ({ default: m.SignCuePanel }))),
  'stream-sweep': lazy(() =>
    import('./StreamSweepPanel').then(m => ({ default: m.StreamSweepPanel }))
  ),
  'audio-cleanup': lazy(() =>
    import('./AudioCleanupPanel').then(m => ({ default: m.AudioCleanupPanel }))
  ),
} as const;

const SECTIONS = ['scope', 'results', 'safety'] as const;

const SECTION_ICONS = { scope: ScanSearch, results: ListChecks, safety: ShieldCheck } as const;

function Section({
  id,
  title,
  children,
}: {
  id: keyof typeof SECTION_ICONS;
  title: string;
  children: ReactNode;
}) {
  const Icon = SECTION_ICONS[id];
  return (
    <section
      id={id}
      data-testid={`repair-section-${id}`}
      className="scroll-mt-4 space-y-3 rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] p-4"
    >
      <h2 className="m-0 flex items-center gap-2 text-sm font-semibold text-foreground">
        <Icon size={15} className="text-[var(--accent)]" aria-hidden="true" />
        {title}
      </h2>
      {children}
    </section>
  );
}

/**
 * One repair tool as its own page: breadcrumb, title, description and the three
 * sections scope, results and safety, with a page outline on wide screens.
 */
export function RepairToolPage({ tool }: { readonly tool: RepairTool }) {
  const { t } = useTranslation('common');
  const [language, setLanguage] = useRepairLanguage();
  const Panel = Panels[tool.id as keyof typeof Panels] as React.ComponentType<{ language: string }>;

  return (
    <div data-testid={`repair-tool-${tool.id}`} className="flex w-full gap-8">
      <div className="min-w-0 max-w-form flex-1 space-y-6">
        <PageHeader
          className="mb-1"
          title={t(`repair_nav.tools.${tool.id}.title`)}
          subtitle={t(`repair_nav.tools.${tool.id}.desc`)}
          breadcrumb={[
            { label: t('repair_page.page_title'), href: '/repair' },
            { label: t(`repair_nav.groups.${tool.group}`) },
            { label: t(`repair_nav.tools.${tool.id}.title`) },
          ]}
        />

        <Section id="scope" title={t('repair_nav.sections.scope')}>
          <details data-testid="repair-scope-help" className="text-xs leading-relaxed text-muted">
            <summary className="cursor-pointer select-none">{t('repair_nav.scope_help')}</summary>
            <p className="m-0 mt-1">{t('repair_page.scope_text')}</p>
          </details>
          <Link
            to="/settings/automation/subtitle"
            className="inline-block text-xs text-[var(--accent)] underline"
          >
            {t('repair_page.scope_link')}
          </Link>
          {tool.usesLanguage ? (
            <label className="flex items-center gap-2 text-xs text-muted">
              {t('repair_nav.language_label')}
              <input
                data-testid="repair-language"
                value={language}
                onChange={e => setLanguage(e.target.value)}
                placeholder="de"
                className="w-20 rounded border border-border bg-page px-2 py-1 text-xs"
              />
              <span className="text-[11px]">{t('repair_nav.language_hint')}</span>
            </label>
          ) : (
            <p className="m-0 text-[11px] text-muted">{t('repair_nav.no_language')}</p>
          )}
        </Section>

        <Section id="results" title={t('repair_nav.sections.results')}>
          <Suspense fallback={<FormSkeleton />}>
            <Panel language={language} />
          </Suspense>
        </Section>

        <Section id="safety" title={t('repair_nav.sections.safety')}>
          <p
            data-testid="repair-warning"
            className="m-0 flex items-start gap-1.5 text-xs leading-relaxed"
            style={{ color: 'var(--warning)' }}
          >
            <TriangleAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
            {t('repair_page.warning')}
          </p>
          {tool.topic && tool.newVideos && (
            <NewVideosNote topic={tool.topic} risk={tool.risk} newVideos={tool.newVideos} />
          )}
        </Section>
      </div>

      <aside
        className="sticky top-4 hidden h-fit w-44 shrink-0 xl:block"
        aria-label={t('repair_nav.on_this_page')}
      >
        <div className="mb-2 text-[10px] font-bold uppercase tracking-[0.06em] text-[var(--text-muted)]">
          {t('repair_nav.on_this_page')}
        </div>
        <ul className="m-0 flex list-none flex-col gap-1 p-0">
          {SECTIONS.map(id => (
            <li key={id}>
              <a
                href={`#${id}`}
                className="text-xs text-[var(--text-secondary)] hover:text-[var(--accent)]"
              >
                {t(`repair_nav.sections.${id}`)}
              </a>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
