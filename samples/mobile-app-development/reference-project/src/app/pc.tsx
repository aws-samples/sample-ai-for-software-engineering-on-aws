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

const LEVEL_NAME: Record<Difficulty, string> = { easy: '简单', normal: '普通', hard: '困难' };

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
          setSynced(n > 0 ? '战绩已同步到云端' : '暂时离线，战绩会在联网后同步');
          if (n > 0) s.refreshProfile().catch(() => {});
        });
      } else {
        setSynced('登录后战绩会同步到云端');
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

  const me = s.profile?.nickname ?? '你';
  const landscape = useLandscape();

  const title = `对战电脑 · ${LEVEL_NAME[level]}`;
  const subtitle = '每人每局有 5 个道具，各能用一次';
  const game = (
    <GameView
      layout={landscape ? 'landscape' : 'stack'}
      title={title}
      subtitle={subtitle}
      onBack={() => (router.canGoBack() ? router.back() : router.replace('/'))}
      mySide={1}
      names={{ 1: me, 2: `电脑（${LEVEL_NAME[level]}）` }}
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
      banner={winner ? null : turn === 1 ? '轮到你了：在画面上按住往后拉，松手扔出' : '电脑正在瞄准…'}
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
        <ResultOverlay win={winner === 1} title={winner === 1 ? '你赢了！' : '电脑赢了'} detail={synced}>
          <Button title="再来一局" onPress={restart} />
          <Button title="返回首页" kind="secondary" onPress={() => router.back()} />
        </ResultOverlay>
      )}
    </Backdrop>
  );
}

const styles = StyleSheet.create({
  page: { alignItems: 'center', paddingHorizontal: 12, paddingTop: 20, paddingBottom: 40, gap: 14 },
});
