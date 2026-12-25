import { useState } from 'react';
import { StyleSheet, Text } from 'react-native';
import { router } from 'expo-router';
import { PolicyView } from '../components/PolicyView';
import { Button, Card, colors } from '../components/ui';
import { api, ApiError } from '../lib/backend';
import { useSession } from '../lib/session';
import { DELETE_ACCOUNT } from '../shared/policy';

/** Delete the account: read what goes, press the delete button, confirm once more. Then the app signs out. */
export default function DeleteAccount() {
  const s = useSession();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const remove = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api<{ deleted: boolean }>('/api/account/delete', {});
      await s.afterAccountDeleted();
      router.replace('/');
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : '删除需要联网，请检查网络后重试');
      setBusy(false);
    }
  };

  const signedIn = s.status === 'signedIn';
  return (
    <PolicyView doc={DELETE_ACCOUNT}>
      <Card style={styles.card}>
        {!signedIn ? (
          <Text style={styles.body}>请先在首页登录，再回到这里删除账号。</Text>
        ) : !confirming ? (
          <Button title="删除账号" onPress={() => setConfirming(true)} />
        ) : (
          <>
            <Text style={styles.warn}>最后确认：账号和所有玩家数据会被永久删除，无法恢复。</Text>
            <Button title="确认永久删除" onPress={remove} busy={busy} />
            <Button title="取消" kind="secondary" onPress={() => setConfirming(false)} disabled={busy} />
          </>
        )}
        {err && <Text style={styles.err}>{err}</Text>}
      </Card>
    </PolicyView>
  );
}

const styles = StyleSheet.create({
  card: { alignItems: 'stretch', gap: 10, maxWidth: 560 },
  body: { fontSize: 15, color: colors.sub, lineHeight: 22 },
  warn: { fontSize: 15, fontWeight: '800', color: colors.red, lineHeight: 22 },
  err: { fontSize: 13, color: colors.red },
});
