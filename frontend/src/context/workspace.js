import { createContext, useContext } from 'react'

export const Workspace = createContext(null)

export function useWorkspace() {
  return useContext(Workspace)
}
