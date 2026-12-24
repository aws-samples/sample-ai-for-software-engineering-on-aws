import { useEffect, useRef, useState } from 'react';
import { GameView, type PlayingThrow } from './GameView';
import { chooseItem, computerAim } from '../shared/ai';
import { STARTING_INVENTORY } from '../shared/items';
import { MAX_HP, nextCloud, randomCloud, randomWind, simulateThrow, type Side } from '../shared/physics';
import { resolveThrow, type DuelState } from '../shared/rules';

const fresh = (): DuelState => ({
  hp: { 1: MAX_HP, 2: MAX_HP },
  shield: { 1: false, 2: false },
  items: { 1: { ...STARTING_INVENTORY }, 2: { ...STARTING_INVENTORY } },
});

/** Two computer cooks playing each other forever: the home page's live preview of the game. */
export function DemoArena({ maxWidth }: { maxWidth?: number }) {
  const [duel, setDuel] = useState<DuelState>(fresh);
  const [wind, setWind] = useState(() => randomWind());
  const [cloud, setCloud] = useState(() => randomCloud());
  const [turn, setTurn] = useState<Side>(1);
  const [playing, setPlaying] = useState<PlayingThrow | null>(null);
  const after = useRef<DuelState | null>(null);
  const seq = useRef(0);

  useEffect(() => {
    if (playing) return;
    const over = duel.hp[1] === 0 || duel.hp[2] === 0;
    const t = setTimeout(
      () => {
        if (over) {
          setDuel(fresh());
          setCloud(randomCloud());
          setTurn(1);
          return;
        }
        const item = chooseItem(wind, cloud, duel.hp[turn], duel.items[turn], 'normal');
        const aim = computerAim(turn, wind, cloud, 'normal', item);
        const r = simulateThrow({ side: turn, angle: aim.angle, power: aim.power, wind, cloudHeight: cloud, item: aim.item });
        const res = resolveThrow(duel, turn, r);
        after.current = res.state;
        seq.current += 1;
        setPlaying({ key: `demo-${seq.current}`, side: turn, item: aim.item, paths: r.paths, outcome: r.outcome, damage: res.damage, blocked: res.blocked, cloudHeight: cloud });
      },
      over ? 2200 : 1300,
    );
    return () => clearTimeout(t);
  }, [playing, duel, turn, wind, cloud]);

  const onPlayed = () => {
    setPlaying(null);
    if (after.current) setDuel(after.current);
    after.current = null;
    setWind(randomWind());
    setCloud((c) => nextCloud(c));
    setTurn((t) => (t === 1 ? 2 : 1));
  };

  return (
    <GameView
      mySide={null}
      names={{ 1: 'Red', 2: 'Blue' }}
      hp={duel.hp}
      shield={duel.shield}
      items={duel.items}
      wind={wind}
      cloudHeight={cloud}
      activeSide={playing ? null : turn}
      canThrow={false}
      deadline={null}
      playing={playing}
      onPlayed={onPlayed}
      hud={false}
      maxWidth={maxWidth}
    />
  );
}
