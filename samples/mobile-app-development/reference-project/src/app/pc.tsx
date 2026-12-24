import { useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet } from 'react-native';
import { router, useLocalSearchParams } from 'expo-router';
import { GameView, type PlayingThrow } from '../components/GameView';
import { Backdrop, Button, ResultOverlay, TopBar, useLandscape } from '../components/ui';
import { useSession } from '../lib/session';
import { queuePcResult, syncPcResults } from '../lib/offline';
import { chooseItem, computerAim, type Difficulty } from '../shared/ai';
import { STARTING_INVENTORY, type ItemId } from '../shared/items';
import { MAX_HP, nextCloud, randomCloud, randomWind, simulateThrow, type Side } from '../shared/physics';
import { resolveThrow, type DuelState } from '../shared/rules';

const freshDuel = (): DuelState => ({
  hp: { 1: MAX_HP, 2: MAX_HP },
  shield: { 1: false, 2: false },
  items: { 1: { ...STARTING_INVENTORY }, 2: { ...STARTING_INVENTORY } },
});

const LEVEL_NAME: Record<Difficulty, string> = { easy: 'Easy', normal: 'Normal', hard: 'Hard' };

// Everything here runs on the phone with the same physics module the server
// uses, so this mode works in airplane mode.
export default function VsComputer() {
  const params = useLocalSearchParams<{ level?: string }>();
  const level: Difficulty = params.level === 'easy' || params.level === 'hard' ? params.level : 'normal';
  const s = useSession();

  // `duel` is what the screen shows; `after` is the state once the flying throw lands.
  const [duel, setDuel] = useState<DuelState>(freshDuel);
  const after = useRef<{ state: DuelState; winner: Side | null } | null>(null);
  const [wind, setWind] = useState(() => randomWind());
  const [cloud, setCloud] = useState(() => randomCloud());
  const [turn, setTurn] = useState<Side>(1);
  const [playing, setPlaying] = useState<PlayingThrow | null>(null);
  const [winner, setWinner] = useState<Side | null>(null);
  const [synced, setSynced] = useState<string | null>(null);
  const seq = useRef(0);

  const play = (side: Side, angle: number, power: number, item: ItemId) => {
    const r = simulateThrow({ side, angle, power, wind, cloudHeight: cloud, item });
    const res = resolveThrow(duel, side, r);
    after.current = { state: res.state, winner: res.winner };
    // Item counts update right away; HP updates when the throw lands.
    setDuel((d) => ({ ...d, items: res.state.items }));
    seq.current += 1;
    setPlaying({ key: `pc-${seq.current}`, side, item, paths: r.paths, outcome: r.outcome, damage: res.damage, blocked: res.blocked, cloudHeight: cloud });
  };

  const onPlayed = () => {
    const t = playing;
    const a = after.current;
    setPlaying(null);
    if (!t || !a) return;
    after.current = null;
    setDuel(a.state);
    const w = a.winner;
    if (w) {
      setWinner(w);
      queuePcResult(w === 1, level);
      if (s.status === 'signedIn') {
        syncPcResults().then((n) => {
          setSynced(n > 0 ? 'Result uploaded' : 'You are offline. The result is uploaded later.');
          if (n > 0) s.refreshProfile().catch(() => {});
        });
      } else {
        setSynced('Results are uploaded after you sign in.');
      }
      return;
    }
    setWind(randomWind());
    setCloud((c) => nextCloud(c));
    setTurn(t.side === 1 ? 2 : 1);
  };

  // The computer's turn: think for a moment, then throw.
  useEffect(() => {
    if (turn !== 2 || playing || winner) return;
    const t = setTimeout(() => {
      const item = chooseItem(wind, cloud, duel.hp[2], duel.items[2], level);
      const aim = computerAim(2, wind, cloud, level, item);
      play(2, aim.angle, aim.power, aim.item);
    }, 1100);
    return () => clearTimeout(t);
    // `play` is recreated every render; the values it reads are listed here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turn, playing, winner, wind, cloud, level, duel]);

  const restart = () => {
    setDuel(freshDuel());
    after.current = null;
    setWind(randomWind());
    setCloud(randomCloud());
    setTurn(1);
    setWinner(null);
    setSynced(null);
  };

  const me = s.profile?.nickname ?? 'You';
  const landscape = useLandscape();

  const title = `Computer · ${LEVEL_NAME[level]}`;
  const subtitle = 'Each player has 5 items, one of each';
  const game = (
    <GameView
      layout={landscape ? 'landscape' : 'stack'}
      title={title}
      subtitle={subtitle}
      onBack={() => (router.canGoBack() ? router.back() : router.replace('/'))}
      mySide={1}
      names={{ 1: me, 2: `Computer (${LEVEL_NAME[level]})` }}
      hp={duel.hp}
      shield={duel.shield}
      items={duel.items}
      wind={wind}
      cloudHeight={cloud}
      activeSide={playing || winner ? null : turn}
      canThrow={turn === 1 && !playing && !winner}
      deadline={null}
      playing={playing}
      onPlayed={onPlayed}
      onThrow={(a, p, item) => play(1, a, p, item)}
      banner={winner ? null : turn === 1 ? 'Your turn: press, pull back and let go to throw' : 'The computer is aiming…'}
      maxWidth={900}
    />
  );

  return (
    <Backdrop>
      {landscape ? (
        game
      ) : (
        <ScrollView contentContainerStyle={styles.page}>
          <TopBar title={title} subtitle={subtitle} />
          {game}
        </ScrollView>
      )}
      {winner && (
        <ResultOverlay win={winner === 1} title={winner === 1 ? 'You win!' : 'The computer wins'} detail={synced}>
          <Button title="Play again" onPress={restart} />
          <Button title="Back to home" kind="secondary" onPress={() => router.back()} />
        </ResultOverlay>
      )}
    </Backdrop>
  );
}

const styles = StyleSheet.create({
  page: { alignItems: 'center', paddingHorizontal: 12, paddingTop: 20, paddingBottom: 40, gap: 14 },
});
