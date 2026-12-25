import { useMemo } from 'react';
import type { LibraryInfo, SeriesInfo } from '@/types/library';

export type Title = Pick<SeriesInfo, 'id' | 'title' | 'year' | 'instance'> & { movie: boolean };
export function titleKey(x: Title) {
  return JSON.stringify([x.movie, x.instance ?? null, x.id]);
}
export function useTitles(data: LibraryInfo, query: string, moviesFirst = false) {
  const all = useMemo(() => {
    const project =
      (movie: boolean) =>
      ({ id, title, year, instance }: Pick<SeriesInfo, 'id' | 'title' | 'year' | 'instance'>) => ({
        id,
        title,
        year,
        instance,
        movie,
        search: title.toLowerCase(),
      });
    const series = data.series.map(project(false));
    const movies = data.movies.map(project(true));
    return moviesFirst ? movies.concat(series) : series.concat(movies);
  }, [data, moviesFirst]);
  const term = query.trim().toLowerCase();
  return useMemo(() => (term ? all.filter(x => x.search.includes(term)) : all), [all, term]);
}
