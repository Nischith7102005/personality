import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';
import { api } from './api';
import Forge from './screens/Forge';
import Home from './screens/Home';
import Talk from './screens/Talk';
import type { AvatarSpec, Person, SystemInfo } from './types';

type View = { name: 'home' } | { name: 'forge' } | { name: 'talk'; personId: string };

export default function App() {
  const [view, setView] = useState<View>({ name: 'home' });
  const [system, setSystem] = useState<SystemInfo | null>(null);
  const [persons, setPersons] = useState<Person[]>([]);
  const [heroSpec, setHeroSpec] = useState<AvatarSpec | null>(null);
  const [booting, setBooting] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [systemPayload, personsPayload] = await Promise.all([api.system(), api.listPersons()]);
      setSystem(systemPayload);
      setPersons(personsPayload.persons);
      if (personsPayload.persons[0]) {
        try {
          const avatar = await api.avatar(personsPayload.persons[0].id);
          setHeroSpec(avatar.spec);
        } catch {
          setHeroSpec(null);
        }
      } else {
        setHeroSpec(null);
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? `${err.message} — is the Persona engine running on port 8787?`
          : 'The Persona engine is unreachable.',
      );
    } finally {
      setBooting(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openPerson = useCallback((personId: string) => {
    setView({ name: 'talk', personId });
  }, []);

  const deletePerson = useCallback(
    async (personId: string) => {
      setBusy(true);
      try {
        await api.deletePerson(personId);
        await load();
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Could not delete that digital human');
      } finally {
        setBusy(false);
      }
    },
    [load],
  );

  if (booting) {
    return (
      <div className="boot">
        <div className="boot-mark">persona</div>
        <p><Loader2 size={15} className="spin" /> starting the engine…</p>
        <small>measuring hardware, indexing memory, checking providers</small>
      </div>
    );
  }

  if (error && !system) {
    return (
      <div className="boot boot-error">
        <div className="boot-mark">persona</div>
        <p><AlertTriangle size={15} /> {error}</p>
        <pre>npm run api</pre>
        <button type="button" className="btn btn-primary" onClick={() => void load()}>
          <RefreshCw size={14} /> try again
        </button>
      </div>
    );
  }

  return (
    <div className="app">
      {view.name === 'home' && (
        <Home
          persons={persons}
          system={system}
          heroSpec={heroSpec}
          busy={busy}
          onCreate={() => setView({ name: 'forge' })}
          onOpen={openPerson}
          onDelete={(id) => void deletePerson(id)}
        />
      )}
      {view.name === 'forge' && (
        <Forge
          system={system}
          onBack={() => {
            setView({ name: 'home' });
            void load();
          }}
          onEnter={(personId) => {
            setView({ name: 'talk', personId });
            void load();
          }}
        />
      )}
      {view.name === 'talk' && (
        <Talk
          personId={view.personId}
          system={system}
          onExit={() => {
            setView({ name: 'home' });
            void load();
          }}
        />
      )}
      {error && system && (
        <div className="global-toast">
          <AlertTriangle size={14} /> {error}
          <button type="button" className="text-btn" onClick={() => setError(null)}>dismiss</button>
        </div>
      )}
    </div>
  );
}
