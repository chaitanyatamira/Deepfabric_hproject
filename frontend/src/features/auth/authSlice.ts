import { createSlice, type PayloadAction } from '@reduxjs/toolkit'

const KEY = 'ct.token'

export interface AuthState {
  token: string | null
  /** Set when the API refused the token, so the sign-in screen can say why it is showing. */
  rejected?: boolean
}

const initialState = (): AuthState => ({ token: localStorage.getItem(KEY), rejected: false })

const authSlice = createSlice({
  name: 'auth',
  initialState,
  reducers: {
    signedIn(state, action: PayloadAction<string>) {
      state.token = action.payload
      state.rejected = false
      localStorage.setItem(KEY, action.payload)
    },
    signedOut(state) {
      state.token = null
      state.rejected = false
      localStorage.removeItem(KEY)
    },
    tokenRejected(state) {
      if (state.token == null) return
      state.token = null
      state.rejected = true
      localStorage.removeItem(KEY)
    },
  },
})

export const { signedIn, signedOut, tokenRejected } = authSlice.actions
export default authSlice.reducer
