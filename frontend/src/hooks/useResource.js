import { useCallback, useEffect, useState } from 'react'
import { isCancelled } from '../services/api'

const LOADING = { data: null, loading: true, error: null }

export default function useResource(load, resourceKey) {
  const [revision, setRevision] = useState(0)
  const [resource, setResource] = useState(null)
  const reload = useCallback(() => setRevision((value) => value + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    const request = { load, revision, resourceKey, loading: false }
    Promise.resolve()
      .then(() => load(controller.signal))
      .then((data) => {
        if (!controller.signal.aborted) setResource({ ...request, data, error: null })
      })
      .catch((error) => {
        if (!controller.signal.aborted && !isCancelled(error)) setResource({ ...request, data: null, error })
      })
    return () => controller.abort()
  }, [load, revision, resourceKey])

  const current = resource?.load === load && resource.revision === revision && resource.resourceKey === resourceKey
  return { ...(current ? resource : LOADING), reload }
}
