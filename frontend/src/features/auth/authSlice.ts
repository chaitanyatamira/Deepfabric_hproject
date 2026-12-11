import { createSlice, type PayloadAction } from '@reduxjs/toolkit'

const KEY = 'ct.token'

export interface AuthState {
  token: string | null
}

const initialState = (): AuthState => ({ token: localStorage.getItem(KEY) })

const authSlice = createSlice({
  name: 'auth',
  initialState,
  reducers: {
    signedIn(state, action: PayloadAction<string>) {
      state.token = action.payload
      localStorage.setItem(KEY, action.payload)
    },
    signedOut(state) {
      state.token = null
      localStorage.removeItem(KEY)
    },
  },
})

export const { signedIn, signedOut } = authSlice.actions
export default authSlice.reducer
