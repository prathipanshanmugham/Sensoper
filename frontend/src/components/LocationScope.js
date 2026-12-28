import { useState, useEffect } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { locationsAPI } from '../utils/api';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './ui/select';

const ALL_VALUE = '__all__';

/** Which branch a screen shows.
 * Admins start with "All branches" and may pick any.
 * Everyone else sees their own branches; with only one, it is chosen for them. */
export function useLocationScope(storageKey) {
  const { user, isAdmin } = useAuth();
  const key = storageKey && user ? `${storageKey}_${user.id}` : null;
  const [locations, setLocations] = useState([]);
  const [locationId, setLocationId] = useState(() => (key && localStorage.getItem(key)) || '');
  const [ready, setReady] = useState(false);

  useEffect(() => {
    locationsAPI.list().then(r => {
      const locs = r.data || [];
      setLocations(locs);
      const stored = key && localStorage.getItem(key);
      if (!isAdmin) {
        if (locs.length === 1) setLocationId(locs[0].id);
        else if (locs.length > 0 && !locs.find(l => l.id === (stored || locationId))) setLocationId(locs[0].id);
        else if (stored) setLocationId(stored);
      } else if (stored && !locs.find(l => l.id === stored)) {
        setLocationId('');
      }
      setReady(true);
    }).catch(() => setReady(true));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin, key, user?.role]);

  useEffect(() => {
    if (key && ready) localStorage.setItem(key, locationId || '');
  }, [locationId, key, ready]);

  const singleLocation = !isAdmin && locations.length === 1;
  const locationLabel = !locationId ? 'All branches' : (locations.find(l => l.id === locationId)?.name || 'One branch');

  return { locations, locationId, setLocationId, locationLabel, isAdmin, singleLocation, ready };
}

export function LocationScopeSelect({ scope, testIdPrefix = 'location-scope', className = 'h-9' }) {
  const { locations, locationId, setLocationId, isAdmin, singleLocation } = scope;
  if (!isAdmin && locations.length === 0) return null;
  return (
    <Select value={locationId || ALL_VALUE} onValueChange={(v) => setLocationId(v === ALL_VALUE ? '' : v)} disabled={singleLocation}>
      <SelectTrigger className={`${className} bg-white`} data-testid={`${testIdPrefix}-select`}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {isAdmin && <SelectItem value={ALL_VALUE}>All branches</SelectItem>}
        {locations.map(l => <SelectItem key={l.id} value={l.id}>{l.name}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}
