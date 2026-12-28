import { useContext } from 'react';
import { QueryClientContext, useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Clapperboard } from 'lucide-react';
export type StudioTarget = {
  timing?: boolean;
  path?: string;
  video?: string;
  at?: number;
  text?: string;
};
function Enabled({ target }: { target: StudioTarget }) {
  const { t } = useTranslation('common');
  const config = useQuery<{ studio_enabled: boolean }>({ queryKey: ['config'], enabled: false });
  if (!config.data?.studio_enabled) return null;
  return (
    <Link
      state={{ studio: target }}
      to="/studio"
      onClick={e => e.stopPropagation()}
      className="inline-flex items-center gap-1 text-xs text-accent"
      aria-label={t(target.timing ? 'studio.timingOpen' : 'studio.open')}
      title={t(target.timing ? 'studio.timingOpen' : 'studio.open')}
    >
      <Clapperboard size={15} />
      {target.timing && t('studio.timingOpen')}
    </Link>
  );
}
export function StudioLink(target: StudioTarget) {
  const client = useContext(QueryClientContext);
  if (!client || !target.path || !/\.(srt|ass)$/i.test(target.path)) return null;
  return <Enabled target={target} />;
}
