import { Linking } from 'react-native';
import { PolicyView } from '../components/PolicyView';
import { Button } from '../components/ui';
import { API_BASE } from '../lib/backend';
import { PRIVACY_POLICY } from '../shared/policy';

export default function Privacy() {
  return (
    <PolicyView doc={PRIVACY_POLICY}>
      <Button
        title="Open the web version in a browser"
        kind="glass"
        onPress={() => Linking.openURL(`${API_BASE}/api/pages/privacy`).catch(() => {})}
        style={{ alignSelf: 'stretch', maxWidth: 560 }}
      />
    </PolicyView>
  );
}
