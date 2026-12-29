// Gives React Native a synchronous localStorage (backed by SQLite), so the
// Amplify auth SDK keeps the session the same way on iOS, Android and web.
// It is a no-op on web, where the browser's localStorage is used.
import 'expo-sqlite/localStorage/install';

import 'expo-router/entry';
