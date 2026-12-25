import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import { BarChart3, Search } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { getDuplicateDialogue, getLanguageAgreement, getSignCues } from '@/api/system/repair';
import { cn } from '@/lib/utils';
import { REPAIR_GROUPS, REPAIR_TOOLS, toolById } from './repairTools';

/**
 * Hit counts of the last finished result per tool. These are the GETs that only read
 * the stored result: opening the navigation never starts a scan.
 */
const COUNT_SOURCES: Record<string, () => Promise<{ count: number; scanned?: boolean }>> = {
  'duplicate-dialogue': getDuplicateDialogue,
  'language-agreement': getLanguageAgreement,
  'sign-cues': getSignCues,
};

function useToolCount(id: string): number | null {
  const source = COUNT_SOURCES[id];
  const { data } = useQuery({
    // Share the panel's full result and its invalidations. Only subscribe
    // to the count here, so scan progress does not redraw the navigation.
    queryKey: [`repair-${id}`],
    select: result => result.scanned !== false ? result.count : null,
    queryFn: source ?? (() => Promise.reject(new Error('no count'))),
    enabled: Boolean(source),
    staleTime: 60_000,
    retry: false,
  });
  return data ?? null;
}

function ToolLink({ id, search, label }: { id: string; search: string; label: string }) {
  const count = useToolCount(id);
  return (
    <NavLink
      to={{ pathname: `/repair/${id}`, search }}
      className={({ isActive }) =>
        cn(
          'flex items-center justify-between gap-2 rounded-[6px] px-3 py-[6px] text-[12px] leading-snug transition-colors duration-150',
          isActive
            ? 'bg-[var(--accent-bg)] font-medium text-[var(--accent)]'
            : 'text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]'
        )
      }
    >
      <span>{label}</span>
      {count !== null && (
        <span
          data-testid={`repair-nav-count-${id}`}
          className="tabular-nums text-[10px] text-[var(--text-muted)]"
        >
          {count}
        </span>
      )}
    </NavLink>
  );
}

const STATISTICS_HREF = '/statistics#repair-cleanup';

/** Second navigation of the repair area: the tools in groups, filtered by a search field. */
export function RepairNav() {
  const { t } = useTranslation('common');
  const { search, pathname } = useLocation();
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const needle = query.trim().toLowerCase();

  const label = (id: string) => t(`repair_nav.tools.${id}.title`);
  const matches = (id: string) =>
    !needle || `${label(id)} ${t(`repair_nav.tools.${id}.desc`)}`.toLowerCase().includes(needle);

  const showEvaluation =
    !needle ||
    t('repair_nav.groups.evaluation').toLowerCase().includes(needle) ||
    t('repair_nav.statistics').toLowerCase().includes(needle);

  const current = pathname.endsWith('/analysis')?'analysis':toolById(pathname.split('/')[2])?.id ?? '';

  return (
    <>
      {/* Phones: one compact select above the content */}
      <div className="md:hidden">
        <label className="sr-only" htmlFor="repair-tool-select">
          {t('repair_nav.tool_select')}
        </label>
        <select
          id="repair-tool-select"
          data-testid="repair-tool-select"
          value={current}
          onChange={e => navigate(`/repair/${e.target.value}${search}`)}
          className="w-full rounded-md border border-[var(--border)] bg-[var(--bg-surface)] px-3 py-2 text-sm"
        >
          <option value="analysis">{t('studio.qaLibrary')}</option>
          {REPAIR_GROUPS.map(group => (
            <optgroup key={group} label={t(`repair_nav.groups.${group}`)}>
              {REPAIR_TOOLS.filter(tool => tool.group === group).map(tool => (
                <option key={tool.id} value={tool.id}>
                  {label(tool.id)}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </div>

      <nav
        data-testid="repair-nav"
        aria-label={t('repair_nav.nav_label')}
        className="hidden md:block shrink-0 w-[210px] min-w-[210px] pr-2 pt-4 pb-6"
      >
        <label className="relative mb-4 block">
          <span className="sr-only">{t('repair_nav.search')}</span>
          <Search
            size={12}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-muted)]"
          />
          <input
            type="search"
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder={t('repair_nav.search')}
            className="w-full rounded-lg border border-[var(--border)] bg-[var(--bg-elevated)] py-2 pl-8 pr-2 text-xs"
          />
        </label>

        {t('studio.qaLibrary').toLowerCase().includes(needle)&&<NavLink className={({isActive})=>'block mb-3 px-3 py-2 text-sm '+(isActive?'text-accent font-bold':'')} to={'/repair/analysis'+search}>{t('studio.qaLibrary')}</NavLink>}
        {REPAIR_GROUPS.map(group => {
          const tools = REPAIR_TOOLS.filter(tool => tool.group === group && matches(tool.id));
          if (tools.length === 0) return null;
          return (
            <div key={group} className="mb-5">
              <div className="mb-1 px-3 text-[10px] font-bold uppercase tracking-[0.06em] text-[var(--text-muted)]">
                {t(`repair_nav.groups.${group}`)}
              </div>
              <div className="flex flex-col gap-[2px]">
                {tools.map(tool => (
                  <ToolLink key={tool.id} id={tool.id} search={search} label={label(tool.id)} />
                ))}
              </div>
            </div>
          );
        })}

        {showEvaluation && (
          <div className="mb-5">
            <div className="mb-1 px-3 text-[10px] font-bold uppercase tracking-[0.06em] text-[var(--text-muted)]">
              {t('repair_nav.groups.evaluation')}
            </div>
            <NavLink
              to={STATISTICS_HREF}
              data-testid="repair-nav-statistics"
              className="flex items-center gap-2 rounded-[6px] px-3 py-[6px] text-[12px] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]"
            >
              <BarChart3 size={12} aria-hidden="true" />
              {t('repair_nav.statistics')}
            </NavLink>
          </div>
        )}

        {needle && !t('studio.qaLibrary').toLowerCase().includes(needle) && !showEvaluation && REPAIR_TOOLS.every(tool => !matches(tool.id)) && (
          <p className="px-3 text-xs text-[var(--text-muted)]">{t('repair_nav.no_match')}</p>
        )}
      </nav>
    </>
  );
}
