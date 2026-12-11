import { combineReducers, configureStore } from '@reduxjs/toolkit'
import { api } from '../api/api'
import auth, { signedOut } from '../features/auth/authSlice'
import toasts from '../features/ui/toastSlice'

const rootReducer = combineReducers({ auth, toasts, [api.reducerPath]: api.reducer })
export type RootState = ReturnType<typeof rootReducer>

export function makeStore(preloaded?: Partial<RootState>) {
  const store = configureStore({
    reducer: rootReducer,
    preloadedState: preloaded,
    middleware: (gDM) => gDM().concat(api.middleware),
  })
  return store
}

export type AppStore = ReturnType<typeof makeStore>
export type AppDispatch = AppStore['dispatch']
export { signedOut }
