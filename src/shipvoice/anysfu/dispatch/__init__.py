"""Many agent servers behind one address, with no load balancer rules and no extra service.

Give every worker the same Redis and they share the calls between them:

    SHIPVOICE_DISPATCH_URL=redis://...

``cloudflare.run_app(server)`` stays as it is. Each new call goes to the least busy worker
with room, whichever worker the request reached, and everything else about that call finds
its way to the worker that has it.

From your own backend, ``DispatchAPI`` places calls and lists or ends the live ones:

    from shipvoice.anysfu.dispatch import DispatchAPI

    async with DispatchAPI() as dispatch:
        call = await dispatch.dial("+15551234567", metadata={"name": "John Doe"})

The dispatcher never starts or stops a worker. With ``shipvoice.autoscale.enable(server)`` your
backend does, from the same count of calls each worker shares here.

Redis holds which workers are up and which worker has which call. Numbers and metadata pass
through it on the way to a worker and are not stored. Install with the ``dispatch`` extra.
"""

from .api import DispatchAPI, DispatchCall, DispatchError

__all__ = ["DispatchAPI", "DispatchCall", "DispatchError"]
